#!/usr/bin/env bash
set -euo pipefail
PROJECT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ACTION="${1:-once}"
CONFIG="${2:-$PROJECT/runtime/capability-evolution/config.json}"
PYTHON="${PERFSAGE_PYTHON:-python3}"
if [[ -z "${PERFSAGE_PYTHON:-}" && -x "$PROJECT/.venv/bin/python" ]]; then PYTHON="$PROJECT/.venv/bin/python"; fi
export PYTHONPATH="$PROJECT/src${PYTHONPATH:+:$PYTHONPATH}"
case "$ACTION" in
  start|stop|status) ACTION="service-$ACTION" ;;
  init|sync-public|once|watch) ;;
  *) echo 'Usage: run_capability_evolution.sh init|sync-public|once|watch|start|stop|status [config] [credential-env-file]' >&2; exit 2 ;;
esac
ARGS=("$ACTION" --config "$CONFIG")
if [[ -n "${3:-}" ]]; then ARGS+=(--environment-file "$3"); fi
exec "$PYTHON" -m perfsage.evolution.cli "${ARGS[@]}"
