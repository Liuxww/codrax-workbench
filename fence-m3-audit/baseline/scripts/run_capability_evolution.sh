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
  init|sync-public|once|watch|export-research|import-proposals|review-candidates|foundation-status|validate-ir|validate-manifest|prepare-implementation|verify-implementation|pipeline-*|package-*|baseline-*) ;;
  *) echo 'Usage: run_capability_evolution.sh COMMAND [config] [env-file, proposal-json, IR-json, candidate-id or task-id] [host-request-json]' >&2; exit 2 ;;
esac
ARGS=("$ACTION" --config "$CONFIG")
if [[ "$ACTION" == pipeline-* || "$ACTION" == package-* || "$ACTION" == baseline-* ]]; then
  if [[ $# -ge 2 ]]; then ARGS+=("${@:3}"); else ARGS+=("${@:2}"); fi
elif [[ "$ACTION" == import-proposals ]]; then
  if [[ -z "${3:-}" ]]; then echo 'import-proposals requires a proposal JSON as argument 3' >&2; exit 2; fi
  ARGS+=(--proposal "$3")
elif [[ "$ACTION" == validate-ir || "$ACTION" == validate-manifest ]]; then
  ARGS+=(--ir "${3:?IR JSON required}")
  if [[ -n "${4:-}" ]]; then ARGS+=(--request "$4"); fi
elif [[ "$ACTION" == prepare-implementation ]]; then ARGS+=(--candidate-id "${3:?candidate id required}")
elif [[ "$ACTION" == verify-implementation ]]; then ARGS+=(--task-id "${3:?task id required}")
elif [[ -n "${3:-}" ]]; then ARGS+=(--environment-file "$3"); fi
exec "$PYTHON" -m perfsage.evolution.cli "${ARGS[@]}"
