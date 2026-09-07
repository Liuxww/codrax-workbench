#!/usr/bin/env bash
# Prepare a reproducible Linux runtime for PerfSage production integration.
# Usage:
#   bash scripts/setup_linux.sh
#   bash scripts/setup_linux.sh --offline --venv /opt/perfsage/.venv
#   bash scripts/setup_linux.sh --skip-system-packages --no-venv
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PATH="${PROJECT_ROOT}/.venv"
CREATE_VENV=1
INSTALL_SYSTEM=1
OFFLINE=0

usage() {
  cat <<'EOF'
Usage: bash scripts/setup_linux.sh [options]

Options:
  --venv PATH              Virtualenv location (default: <project>/.venv)
  --no-venv                Use the current Python environment.
  --offline                Do not access a PyPI index; dependencies must exist in a local mirror/cache.
  --skip-system-packages   Do not invoke apt/dnf/yum/zypper/pacman for ripgrep.
  -h, --help               Show this help.

The script installs/checks ripgrep, installs PerfSage with report and dev
dependencies, then runs a bounded source-retrieval smoke check and fast tests.
It never downloads source code, configures a model endpoint, or sends data out.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --venv) VENV_PATH="$2"; shift 2 ;;
    --no-venv) CREATE_VENV=0; shift ;;
    --offline) OFFLINE=1; shift ;;
    --skip-system-packages) INSTALL_SYSTEM=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log() { printf '\n[PerfSage setup] %s\n' "$*"; }
fail() { printf '\n[PerfSage setup] ERROR: %s\n' "$*" >&2; exit 1; }

command -v python3 >/dev/null 2>&1 || fail "python3 is required (Python >= 3.8)."
PYTHON_BIN="$(command -v python3)"
"${PYTHON_BIN}" - <<'PY'
import sys
if sys.version_info < (3, 8):
    raise SystemExit("Python >= 3.8 is required; found %s" % (sys.version.split()[0],))
PY

install_ripgrep() {
  if command -v rg >/dev/null 2>&1; then
    log "ripgrep found: $(command -v rg)"
    return
  fi
  [[ "${INSTALL_SYSTEM}" == "1" ]] || fail "rg is missing. Install ripgrep or rerun without --skip-system-packages."
  [[ "${EUID}" == "0" ]] && SUDO=() || SUDO=(sudo)
  command -v "${SUDO[0]:-true}" >/dev/null 2>&1 || fail "rg is missing and sudo is unavailable. Install ripgrep manually."
  log "Installing ripgrep through the detected Linux package manager"
  if command -v apt-get >/dev/null 2>&1; then
    "${SUDO[@]}" apt-get update
    "${SUDO[@]}" apt-get install -y ripgrep
  elif command -v dnf >/dev/null 2>&1; then
    "${SUDO[@]}" dnf install -y ripgrep
  elif command -v yum >/dev/null 2>&1; then
    "${SUDO[@]}" yum install -y ripgrep
  elif command -v zypper >/dev/null 2>&1; then
    "${SUDO[@]}" zypper --non-interactive install ripgrep
  elif command -v pacman >/dev/null 2>&1; then
    "${SUDO[@]}" pacman -Sy --noconfirm ripgrep
  else
    fail "No supported package manager found. Install ripgrep manually, then rerun."
  fi
  command -v rg >/dev/null 2>&1 || fail "ripgrep installation did not make rg available on PATH."
}

install_ripgrep

if [[ "${CREATE_VENV}" == "1" ]]; then
  if [[ ! -x "${VENV_PATH}/bin/python" ]]; then
    log "Creating virtual environment: ${VENV_PATH}"
    "${PYTHON_BIN}" -m venv "${VENV_PATH}"
  fi
  PYTHON_BIN="${VENV_PATH}/bin/python"
fi

log "Using Python: $(${PYTHON_BIN} --version)"
"${PYTHON_BIN}" -m pip --version >/dev/null || fail "pip is required in the selected Python environment."

PIP_ARGS=()
if [[ "${OFFLINE}" == "1" ]]; then
  PIP_ARGS+=(--no-index)
fi
log "Installing local PerfSage package and declared report/dev dependencies"
"${PYTHON_BIN}" -m pip install "${PIP_ARGS[@]}" -e "${PROJECT_ROOT}[report,dev]"

cd "${PROJECT_ROOT}"
log "Verifying ripgrep and bounded local source retrieval"
rg --version | head -n 1
PYTHONPATH="${PROJECT_ROOT}/src:${PROJECT_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" \
  "${PYTHON_BIN}" - <<'PY'
from pathlib import Path
from perfsage.code_workspace import LocalCodeWorkspace

root = Path("examples/demo_code_workspace").resolve()
workspace = LocalCodeWorkspace([root])
hits = workspace.search(["DemoFrameCoordinator.readConfigOnFrame"])
if not hits:
    raise SystemExit("source retrieval smoke check found no expected demo anchor")
print("source retrieval smoke check: %d hit(s), mode=%s" % (
    len(hits), "ripgrep" if workspace._rg_executable else "bounded_python_fallback",
))
PY

log "Running fast regression tests"
PYTHONPATH="${PROJECT_ROOT}/src:${PROJECT_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" \
  "${PYTHON_BIN}" scripts/run_tests.py

log "Ready. Activate this environment with: source '${VENV_PATH}/bin/activate'"
