#!/bin/bash
# Run each recipe in RECIPES_JSON (a JSON array of repo-relative paths) with the AutoPkg command in AUTOPKG, plus any extra arguments given to this script.
# Every recipe runs even if an earlier one fails; failures are reported as annotations and in the job summary, and the script exits non-zero if any failed.
set -uo pipefail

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
    else
        failed=1
        echo "::error file=$recipe::autopkg run exited with $rc"
        echo "| \`$recipe\` | **failed** ($rc) |" >> "$summary"
    fi
done < <(jq -r '.[]' <<< "$RECIPES_JSON")

exit "$failed"
