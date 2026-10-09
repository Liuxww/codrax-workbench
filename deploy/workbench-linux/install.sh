#!/usr/bin/env bash
# Initial installation only; never starts services or changes the firewall.
set -euo pipefail
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# -ge 2 && $# -le 3 ]] || fail 'Usage: sudo bash install.sh SOURCE_PROJECT GENERATED_CONFIG_DIR [OFFLINE_WHEELHOUSE]'
[[ $EUID -eq 0 ]] || fail 'Run as root on the target Linux server.'
source_project=$(realpath -- "$1")
config=$(realpath -- "$2")
[[ -f "$source_project/src/perfsage/workbench/cli.py" && -f "$source_project/pyproject.toml" ]] || fail 'Full PerfSage source project required.'
for file in deployment.json perfsage.conf perfsage.service layout.json; do
    [[ -f "$config/$file" ]] || fail "Missing generated file: $file"
done
for binary in python3 useradd getent install systemctl nginx nologin id; do
    command -v "$binary" >/dev/null || fail "Install prerequisite first: $binary"
done
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required"'
project=$(python3 -c 'import json,sys; from pathlib import Path; v=json.load(open(sys.argv[1])); assert v["schema"]=="workbench-project-layout/1"; p=Path(v["project_root"]); assert p.is_absolute() and p==p.resolve(); print(p)' "$config/layout.json")
runtime="$project/runtime"
[[ "$source_project" == "$project" ]] || fail 'Source project and generated layout must match.'
[[ ! -L "$runtime" ]] || fail 'runtime must be a real directory inside the project, not a symlink.'
[[ ! -e "$runtime/venv" && ! -e "$runtime/config/deployment.json" && ! -e /etc/systemd/system/perfsage.service && ! -L /etc/systemd/system/perfsage.service ]] || fail 'Existing installation found; use update.py for project layout or review legacy migration first.'
pip_options=()
if [[ $# -eq 3 ]]; then
    wheelhouse=$(realpath -- "$3")
    [[ -d "$wheelhouse" ]] || fail 'Wheelhouse must be a directory for this Linux/Python architecture.'
    pip_options=(--no-index --find-links "$wheelhouse")
fi
install -d -m 0755 "$runtime" "$runtime/tools"
install -d -m 0700 "$runtime/build" "$runtime/build/tmp"
export TMPDIR="$runtime/build/tmp" TMP="$runtime/build/tmp" TEMP="$runtime/build/tmp"
export PIP_CACHE_DIR="$runtime/build/pip-cache"
export PYTHONPATH="$project/src"
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python3 "$script_dir/source_runtime.py" "$project" "$runtime/venv" "${wheelhouse:-}"
# Validate the generated boundary with the source implementation.
"$runtime/venv/bin/python" -c 'import sys; from perfsage.workbench.deployment import load_deployment; load_deployment(sys.argv[1],8765)' "$config/deployment.json"
if ! getent passwd perfsage >/dev/null; then
    useradd --system --user-group --home-dir "$runtime/data" --shell "$(command -v nologin)" perfsage
fi
[[ "$(id -u perfsage)" != 0 ]] || fail 'perfsage must not be a root-equivalent account.'
getent group perfsage >/dev/null || fail 'Existing perfsage account needs its dedicated perfsage group.'
install -d -o perfsage -g perfsage -m 0700 "$runtime/data" "$runtime/data/tmp" "$runtime/backups"
install -d -m 0755 "$runtime/logs"
install -d -m 0777 "$runtime/nginx-tmp"
chmod 1777 "$runtime/nginx-tmp"
install -d -o root -g perfsage -m 0750 "$runtime/config"
install -o root -g perfsage -m 0640 "$config/deployment.json" "$runtime/config/deployment.json"
install -o root -g root -m 0644 "$config/perfsage.service" "$runtime/config/perfsage.service"
ln -s "$runtime/config/perfsage.service" /etc/systemd/system/perfsage.service
# nginx include directory varies by distribution. Review and copy manually.
install -o root -g root -m 0644 "$config/perfsage.conf" "$runtime/config/perfsage.nginx.conf"
install -o root -g root -m 0644 "$config/layout.json" "$runtime/config/layout.json"
systemctl daemon-reload
printf '%s\n' 'Installed, not started. Initialize the login account interactively, install/review nginx config, then follow README.md.'
