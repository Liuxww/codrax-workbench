#!/usr/bin/env bash
# Initial installation only; never starts services or changes the firewall.
set -euo pipefail
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# -ge 2 && $# -le 3 ]] || fail 'Usage: sudo bash install.sh WHEEL GENERATED_CONFIG_DIR [OFFLINE_WHEELHOUSE]'
[[ $EUID -eq 0 ]] || fail 'Run as root on the target Linux server.'
wheel=$(realpath -- "$1")
config=$(realpath -- "$2")
[[ -f "$wheel" && "$wheel" == *.whl ]] || fail 'A built PerfSage wheel is required.'
for file in deployment.json perfsage.conf perfsage.service; do
    [[ -f "$config/$file" ]] || fail "Missing generated file: $file"
done
for binary in python3 useradd getent install systemctl nginx nologin id; do
    command -v "$binary" >/dev/null || fail "Install prerequisite first: $binary"
done
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required"'
[[ ! -e /opt/perfsage/venv && ! -e /etc/perfsage/deployment.json && ! -e /etc/systemd/system/perfsage.service ]] || fail 'Existing installation found; use documented stopped-service upgrade procedure.'
pip_options=()
if [[ $# -eq 3 ]]; then
    wheelhouse=$(realpath -- "$3")
    [[ -d "$wheelhouse" ]] || fail 'Wheelhouse must be a directory for this Linux/Python architecture.'
    pip_options=(--no-index --find-links "$wheelhouse")
fi
install -d -m 0755 /opt/perfsage
python3 -m venv /opt/perfsage/venv
/opt/perfsage/venv/bin/python -m pip install "${pip_options[@]}" "${wheel}[workbench]"
# Validate the generated boundary with the installed implementation.
/opt/perfsage/venv/bin/python -c 'import sys; from perfsage.workbench.deployment import load_deployment; load_deployment(sys.argv[1],8765)' "$config/deployment.json"
if ! getent passwd perfsage >/dev/null; then
    useradd --system --user-group --home-dir /var/lib/perfsage --shell "$(command -v nologin)" perfsage
fi
[[ "$(id -u perfsage)" != 0 ]] || fail 'perfsage must not be a root-equivalent account.'
getent group perfsage >/dev/null || fail 'Existing perfsage account needs its dedicated perfsage group.'
install -d -o perfsage -g perfsage -m 0700 /var/lib/perfsage
install -d -o root -g perfsage -m 0750 /etc/perfsage
install -o root -g perfsage -m 0640 "$config/deployment.json" /etc/perfsage/deployment.json
install -o root -g root -m 0644 "$config/perfsage.service" /etc/systemd/system/perfsage.service
# nginx include directory varies by distribution. Review and copy manually.
install -o root -g root -m 0644 "$config/perfsage.conf" /etc/perfsage/perfsage.nginx.conf
systemctl daemon-reload
printf '%s\n' 'Installed, not started. Initialize the login account interactively, install/review nginx config, then follow README.md.'
