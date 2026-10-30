#!/usr/bin/env bash
set -euo pipefail
trap 'printf "setup failed at line %s: %s\n" "$LINENO" "$BASH_COMMAND" >&2' ERR
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [[ $(uname -s) != Linux ]]; then
    printf 'Run setup-linux.sh on the destination Linux machine.\n' >&2
    exit 2
fi
PYTHON=${PYTHON:-python3}
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,10), "Python >=3.10 is required"'
"$PYTHON" -B "$ROOT/check_install.py" --source-only
if [[ -n ${CXX:-} ]]; then
    COMPILER=$(command -v -- "$CXX")
elif command -v clang++ >/dev/null 2>&1; then
    COMPILER=$(command -v clang++)
else
    COMPILER=$(command -v g++)
fi
printf 'Building with %s\n' "$COMPILER"
"$PYTHON" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/python" -m pip install 'pip>=21.3'
"$ROOT/.venv/bin/python" -m pip install -e "$ROOT"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$ROOT/lib" "$ROOT/.build-cache" "$ROOT/.tmp"
export TMPDIR="$ROOT/.tmp"
"$ROOT/.venv/bin/python" -B "$ROOT/build.py" --compiler "$COMPILER" \
    --output "$ROOT/lib/codrax_matching.so" --incremental \
    --cache-dir "$ROOT/.build-cache" --jobs "${BUILD_JOBS:-4}"
"$ROOT/.venv/bin/python" -B "$ROOT/check_install.py"
printf 'Ready. Place scope_catalog.py and its dependencies in %s/local_tools, then run bash run-linux.sh --help\n' "$ROOT"
