#!/usr/bin/env bash
set -euo pipefail
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON=${PYTHON:-python3}
if [[ ! -f "$ROOT/lib/codrax_matching.so" ]]; then
    printf 'Native library missing; run bash setup-linux.sh first.\n' >&2
    exit 2
fi
export PYTHONDONTWRITEBYTECODE=1
exec "$PYTHON" -B "$ROOT/run.py" "$@"
