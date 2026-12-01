#!/bin/bash
# Run each recipe in RECIPES_JSON (a JSON array of repo-relative paths) with the AutoPkg command in AUTOPKG, plus any extra arguments given to this script.
# Every recipe runs even if an earlier one fails; failures are reported as annotations and in the job summary, and the script exits non-zero if any failed.
# If RESULTS_FILE is set, a "passed<TAB>path" or "failed<TAB>path" line is appended to it for each recipe.
set -uo pipefail
results="${RESULTS_FILE:-/dev/null}"

failed=0
summary="${GITHUB_STEP_SUMMARY:-/dev/null}"
echo "| Recipe | Result |" >> "$summary"
echo "| --- | --- |" >> "$summary"

while IFS= read -r recipe; do
    echo "::group::$recipe"
    # shellcheck disable=SC2086
    $AUTOPKG run -vv --search-dir "$GITHUB_WORKSPACE" "$@" "$GITHUB_WORKSPACE/$recipe"
    rc=$?
    echo "::endgroup::"
    if [ "$rc" -eq 0 ]; then
        echo "| \`$recipe\` | passed |" >> "$summary"
        printf 'passed\t%s\n' "$recipe" >> "$results"
    else
        failed=1
        echo "::error file=$recipe::autopkg run exited with $rc"
        echo "| \`$recipe\` | **failed** ($rc) |" >> "$summary"
        printf 'failed\t%s\n' "$recipe" >> "$results"
    fi
done < <(jq -r '.[]' <<< "$RECIPES_JSON")

exit "$failed"
