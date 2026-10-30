#!/usr/bin/env bash
set -euo pipefail
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [[ ! -x "$ROOT/.venv/bin/python" || ! -f "$ROOT/lib/codrax_matching.so" ]]; then
    printf 'Linux environment or native library missing; run bash setup-linux.sh first.\n' >&2
    exit 2
fi
export PYTHONDONTWRITEBYTECODE=1
exec "$ROOT/.venv/bin/python" -B "$ROOT/run.py" "$@"
