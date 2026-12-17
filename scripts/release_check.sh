#!/usr/bin/env bash
# Pre-release check: runs a repository's unit and fitness suites on every Python version the CI
# battery's gate jobs use, the way the gate does (a fresh environment per version, dependencies
# from the repository's own pyproject.toml, so insetu gets akasa through its pin).
#
#   scripts/release_check.sh                 # check the repository this script lives in (insetu)
#   scripts/release_check.sh ../akasa        # check another repository (akasa, sutram)
#   scripts/release_check.sh --local-akasa   # insetu against ../akasa as checked out, not the pinned release
#   PYTHONS="3.12" scripts/release_check.sh  # override the version list
#   scripts/release_check.sh --junitxml OUT  # also write the results as JUnit (the Tests tab's release profile)
#
# Needs uv (https://docs.astral.sh/uv/); uv fetches any Python version that is missing.
# Environments are cached under ~/.cache/callosemic-release-check, so later runs are quick.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
insetu_root="$(cd "$script_dir/.." && pwd)"
repo="$insetu_root"
local_akasa=0
junit_out=""
while [ $# -gt 0 ]; do
    case "$1" in
        --local-akasa) local_akasa=1 ;;
        --junitxml)
            [ $# -ge 2 ] || { echo "release_check: --junitxml needs a path." >&2; exit 2; }
            junit_out="$2"; shift ;;
        --junitxml=*) junit_out="${1#--junitxml=}" ;;
        -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
        *) repo="$(cd "$1" && pwd)" ;;
    esac
    shift
done
name="$(basename "$repo")"
# The check tests what the repository's own pins install, never a package the caller's PYTHONPATH happens to point at.
unset PYTHONPATH

if ! command -v uv >/dev/null 2>&1; then
    echo "release_check: uv is not installed (https://docs.astral.sh/uv/)." >&2
    exit 2
fi

# Same versions as the battery's gate jobs, read from the workflow so the two never drift apart.
battery="$insetu_root/.github/workflows/battery.yml"
if [ -z "${PYTHONS:-}" ]; then
    PYTHONS="$(grep -E 'role: gate' "$battery" | sed -E 's/.*python: "([0-9.]+)".*/\1/' | tr '\n' ' ')"
fi
if [ -z "${PYTHONS// /}" ]; then
    echo "release_check: could not read the gate's Python versions from $battery; set PYTHONS." >&2
    exit 2
fi

extras=""
[ "$name" = "insetu" ] && extras="[all,test]"
[ "$name" = "akasa" ] && extras="[test]"
cache_root="${XDG_CACHE_HOME:-$HOME/.cache}/callosemic-release-check"
mkdir -p "$cache_root"

# One check per repository at a time: runs share the cached environments, so a second one would install over the
# first's packages. A lock left by a run that was killed is taken over.
lock="$cache_root/$name.lock"
if ! mkdir "$lock" 2>/dev/null; then
    holder="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
        echo "release_check: another check of $name is running (pid $holder)." >&2
        exit 2
    fi
fi
echo $$ >"$lock/pid"
trap 'rm -rf "$lock"' EXIT

# With --junitxml, each suite's log is kept beside the JUnit file (the next run would overwrite the cached copy), the
# suites' output also goes to this script's own output so a live log shows progress, and the JUnit is rewritten after
# every step, so a run that is stopped or times out still reports what finished.
results_dir=""
[ -n "$junit_out" ] && mkdir -p "$(dirname "$junit_out")" && results_dir="$(cd "$(dirname "$junit_out")" && pwd)"

declare -a summary=()
declare -a junit_entries=()
failed=0

record() {  # record <python> <step> <ok|fail> <log>
    local kept="$4"
    if [ -n "$results_dir" ]; then
        kept="$results_dir/release_check-$name-py$1-$2.log"
        cp "$4" "$kept" 2>/dev/null || kept="$4"
    fi
    if [ "$3" = ok ]; then
        summary+=("ok    $name  py$1  $2")
    else
        summary+=("FAIL  $name  py$1  $2   (log: $kept)")
        failed=1
    fi
    junit_entries+=("$1:$2:$3:$kept")
    if [ -n "$junit_out" ]; then
        python3 "$script_dir/release_check_junit.py" "$junit_out" "$name" "${junit_entries[@]}"
    fi
}

run_logged() {  # run_logged <log> <command...>: output to the log, and also to this script's output with --junitxml
    local log="$1"; shift
    if [ -n "$junit_out" ]; then
        "$@" 2>&1 | tee "$log"
    else
        "$@" >"$log" 2>&1
    fi
}

for py in $PYTHONS; do
    venv="$cache_root/$name-py$py"
    mkdir -p "$cache_root/logs"
    setup_log="$cache_root/logs/$name-py$py-setup.log"
    echo
    echo "=== $name · Python $py ==="
    # A version that cannot be set up is reported as its own failure, and the other versions still run.
    if ! run_logged "$setup_log" bash -c '
        set -euo pipefail
        uv venv --quiet --allow-existing --python "$1" "$2"
        VIRTUAL_ENV="$2" uv pip install --quiet --python "$2/bin/python" -e "$3"
        if [ "$4" = 1 ]; then VIRTUAL_ENV="$2" uv pip install --quiet --python "$2/bin/python" --no-deps -e "$5"; fi
    ' _ "$py" "$venv" "$repo$extras" "$([ "$local_akasa" = 1 ] && [ "$name" = insetu ] && echo 1 || echo 0)" "$insetu_root/../akasa"; then
        record "$py" setup fail "$setup_log"
        continue
    fi
    # Test-only Node packages (sutram's fake-indexeddb), installed once per repository from its lock file.
    if [ -f "$repo/package-lock.json" ] && [ ! -d "$repo/node_modules" ]; then
        (cd "$repo" && npm ci --no-audit --no-fund --silent) || true
    fi
    for suite in run_unit_tests fitness_functions; do
        suite_args=""
        [ "$suite" = run_unit_tests ] && [ "$name" = insetu ] && suite_args="--no-fitness"
        # shellcheck disable=SC2086
        # shellcheck disable=SC1091
        if (cd "$repo" && source "$venv/bin/activate" && run_logged "$venv/last_$suite.log" python "tests/$suite.py" $suite_args); then
            record "$py" "$suite" ok "$venv/last_$suite.log"
        else
            record "$py" "$suite" fail "$venv/last_$suite.log"
        fi
    done
done

echo
echo "=== Release check: $name ==="
printf '%s\n' "${summary[@]}"
if [ "$failed" = 1 ]; then
    echo "Not ready: fix the failures above (each log has the full output)."
    exit 1
fi
echo "Ready: every gate version passes."
