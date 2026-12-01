#!/usr/bin/env python3
"""
Decide which recipes the test workflow runs, and write two GitHub Actions matrices to $GITHUB_OUTPUT (or stdout when run locally).

linux: download recipes, run with `autopkg run --check` on Linux. This catches URLs and feeds that have stopped working.

macos: download, pkg and munki recipes, run in full on macOS. This also covers code signature verification, packaging and munki imports.

Each matrix entry is one recipe folder, so every runner tests one app's recipes in order and the folders run in parallel. Deprecated recipes are skipped because they are expected to fail, and install recipes are skipped because they would install software on the runner.

Which recipes are selected depends on the event:
- schedule, or workflow_dispatch with no recipes given: every recipe
- workflow_dispatch with recipes given: those recipes (paths or folder names, separated by commas or newlines) and anything that inherits from them
- pull_request and push: the recipes changed in CHANGED_FILES, recipes that inherit from them, and every recipe in a folder whose processor changed. A change to this script or the workflow selects every recipe.
"""

import json
import os
import plistlib
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CI_FILES = {
    ".github/scripts/plan_recipe_tests.py",
    ".github/workflows/test-recipes.yml",
}
KIND_ORDER = {"download": 0, "pkg": 1, "munki": 2}


def load_recipes():
    recipes = {}
    for path in sorted(REPO.glob("*/*.recipe")):
        with open(path, "rb") as f:
            recipe = plistlib.load(f)
        recipes[recipe["Identifier"]] = {
            "path": path.relative_to(REPO).as_posix(),
            "recipe": recipe,
        }
    return recipes


def ancestors(identifier, recipes):
    chain = []
    parent = recipes[identifier]["recipe"].get("ParentRecipe")
    while parent in recipes:
        chain.append(parent)
        parent = recipes[parent]["recipe"].get("ParentRecipe")
    return chain


def is_deprecated(identifier, recipes):
    for ident in [identifier] + ancestors(identifier, recipes):
        for step in recipes[ident]["recipe"].get("Process", []):
            if step.get("Processor") == "DeprecationWarning":
                return True
    return False


def kind(path):
    return path.rsplit(".", 2)[-2]


def select(recipes, event, changed, requested):
    everything = set(recipes)
    if event == "schedule" or (event == "workflow_dispatch" and not requested):
        return everything
    if event == "workflow_dispatch":
        wanted = set()
        for item in requested:
            item = item.strip().strip("/")
            wanted |= {
                i
                for i, r in recipes.items()
                if r["path"] == item or r["path"].split("/")[0] == item
            }
        seeds = wanted
    else:
        if changed & CI_FILES:
            return everything
        seeds = {i for i, r in recipes.items() if r["path"] in changed}
        changed_processor_dirs = {
            p.split("/")[0] for p in changed if p.endswith(".py") and "/" in p
        }
        seeds |= {
            i
            for i, r in recipes.items()
            if r["path"].split("/")[0] in changed_processor_dirs
        }
    # Recipes that inherit from a selected recipe are affected by it too.
    return seeds | {i for i in everything if seeds & set(ancestors(i, recipes))}


def matrix(entries):
    by_folder = defaultdict(list)
    for path in entries:
        by_folder[path.split("/")[0]].append(path)
    include = []
    for folder in sorted(by_folder):
        paths = sorted(by_folder[folder], key=lambda p: (KIND_ORDER.get(kind(p), 9), p))
        include.append({"folder": folder, "recipes": paths})
    return {"include": include}


def main():
    recipes = load_recipes()
    event = os.environ.get("EVENT", "workflow_dispatch")
    changed = {
        line.strip()
        for line in os.environ.get("CHANGED_FILES", "").splitlines()
        if line.strip()
    }
    requested = [
        x
        for x in os.environ.get("REQUESTED_RECIPES", "").replace(",", "\n").splitlines()
        if x.strip()
    ]

    selected = select(recipes, event, changed, requested)
    runnable = [i for i in selected if not is_deprecated(i, recipes)]
    linux = [
        recipes[i]["path"] for i in runnable if kind(recipes[i]["path"]) == "download"
    ]
    macos = [
        recipes[i]["path"] for i in runnable if kind(recipes[i]["path"]) in KIND_ORDER
    ]

    outputs = {
        "linux_matrix": json.dumps(matrix(linux)),
        "macos_matrix": json.dumps(matrix(macos)),
        "has_linux": str(bool(linux)).lower(),
        "has_macos": str(bool(macos)).lower(),
    }
    summary = f"Selected {len(macos)} recipes for macOS and {len(linux)} download recipes for the Linux check ({event})."
    print(summary, file=sys.stderr)
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a") as f:
            for key, value in outputs.items():
                f.write(f"{key}={value}\n")
    else:
        print(
            json.dumps(
                {
                    k: json.loads(v) if k.endswith("matrix") else v
                    for k, v in outputs.items()
                },
                indent=2,
            )
        )
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write(summary + "\n")


if __name__ == "__main__":
    main()
