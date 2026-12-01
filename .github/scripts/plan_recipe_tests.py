#!/usr/bin/env python3
"""
Decide which recipes the test workflow runs. There are two modes, and each writes its results to $GITHUB_OUTPUT (or prints them when run locally).

plan: pick the recipes to test and group them by recipe folder. Each folder becomes one entry in folder_matrix, and the workflow runs one pipeline per folder in parallel: first its download recipes are checked with `autopkg run --check` on Linux (linux_recipes), which catches URLs and feeds that have stopped working, then its download, pkg and munki recipes run in full on macOS (macos_candidates), which also covers code signature verification, packaging and munki imports. Every candidate's download recipe is in the folder's linux_recipes, even if only a child recipe changed.

macos: run at the end of a folder's Linux job. Given the Linux results (LINUX_RESULTS, a file of "passed<TAB>path" or "failed<TAB>path" lines), build the macOS matrix from the candidates whose own download recipe and download ancestors passed, so recipes with a broken download don't take up a macOS runner.

Deprecated recipes are skipped because they are expected to fail, and install recipes are skipped because they would install software on the runner.

Which recipes plan selects depends on the event:
- schedule, or workflow_dispatch with no recipes given: every recipe
- workflow_dispatch with recipes given: those recipes (paths or folder names, separated by commas or newlines) and anything that inherits from them
- pull_request and push: the recipes changed in CHANGED_FILES, recipes that inherit from them, and every recipe in a folder whose processor changed. A change to the workflow or its scripts selects every recipe.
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
    ".github/scripts/run_recipes.sh",
    ".github/workflows/test-recipes.yml",
    ".github/workflows/test-folder.yml",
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


def download_paths(identifier, recipes):
    """The download recipes a recipe depends on: itself if it is one, plus any download ancestors."""
    chain = [identifier] + ancestors(identifier, recipes)
    return [recipes[i]["path"] for i in chain if kind(recipes[i]["path"]) == "download"]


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


def write_outputs(outputs, summary):
    print(summary, file=sys.stderr)
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a") as f:
            for key, value in outputs.items():
                f.write(f"{key}={value}\n")
    else:
        print(json.dumps({k: json.loads(v) for k, v in outputs.items()}, indent=2))
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write(summary + "\n")


def plan(recipes):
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
    macos = sorted(
        recipes[i]["path"] for i in runnable if kind(recipes[i]["path"]) in KIND_ORDER
    )
    linux = sorted(
        {
            p
            for i in runnable
            if recipes[i]["path"] in macos
            for p in download_paths(i, recipes)
        }
    )

    # One pipeline per recipe folder: its Linux check, then its macOS run.
    folders = defaultdict(lambda: {"linux": [], "macos": []})
    for path in linux:
        folders[path.split("/")[0]]["linux"].append(path)
    for path in macos:
        folders[path.split("/")[0]]["macos"].append(path)
    include = [
        {
            "folder": folder,
            "linux_recipes": folders[folder]["linux"],
            "macos_candidates": sorted(
                folders[folder]["macos"], key=lambda p: (KIND_ORDER.get(kind(p), 9), p)
            ),
        }
        for folder in sorted(folders)
    ]

    write_outputs(
        {
            "folder_matrix": json.dumps({"include": include}),
            "has_folders": json.dumps(bool(include)),
        },
        f"Selected {len(linux)} download recipes for the Linux check and {len(macos)} recipes for macOS, in {len(include)} folders ({event}).",
    )


def plan_macos(recipes):
    candidates = json.loads(os.environ.get("MACOS_CANDIDATES") or "[]")
    results = {}
    results_path = os.environ.get("LINUX_RESULTS", "")
    if results_path and os.path.exists(results_path):
        with open(results_path) as f:
            for line in f:
                if "\t" in line:
                    status, path = line.rstrip("\n").split("\t", 1)
                    results[path] = status
    by_path = {r["path"]: i for i, r in recipes.items()}

    macos, skipped = [], []
    for path in candidates:
        downloads = download_paths(by_path[path], recipes)
        if all(results.get(p) == "passed" for p in downloads):
            macos.append(path)
        else:
            skipped.append(path)

    summary = f"{len(macos)} recipes will run on macOS."
    if skipped:
        names = ", ".join(f"`{p}`" for p in skipped)
        summary += (
            f" Skipped {len(skipped)} whose download failed the Linux check: {names}"
        )
    write_outputs(
        {
            "macos_recipes": json.dumps(macos),
            "has_macos": json.dumps(bool(macos)),
        },
        summary,
    )


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plan"
    {"plan": plan, "macos": plan_macos}[mode](load_recipes())
