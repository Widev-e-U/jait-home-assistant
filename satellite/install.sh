#!/usr/bin/env bash
# Install the Jait voice satellite on the speaker itself.
#
#   sudo ./install.sh
#
# Idempotent: re-run it after copying new code over. It installs the client into
# /opt/jait-satellite, builds a virtualenv, writes the credential file once and
# installs the systemd unit. The service stays stopped while the credential file
# still carries the placeholder password.
set -eu

APP_DIR=/opt/jait-satellite
ENV_FILE=/etc/jait-satellite.env
UNIT_FILE=/etc/systemd/system/jait-satellite.service
HERE=$(cd "$(dirname "$0")" && pwd)

die() {
    echo "error: $*" >&2
    exit 1
}

[ "$(id -u)" -eq 0 ] || die "run this with sudo"
[ -f "$HERE/jait_satellite.py" ] || die "jait_satellite.py is not next to this script"

if command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
        python3 python3-venv libportaudio2 alsa-utils
elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache python3 py3-pip portaudio alsa-utils
else
    echo "warning: neither apt-get nor apk found, assuming python3, venv and PortAudio exist"
fi

install -d -m 755 "$APP_DIR"
install -m 644 "$HERE/jait_satellite.py" "$HERE/requirements.txt" "$APP_DIR/"

[ -x "$APP_DIR/venv/bin/python" ] || python3 -m venv "$APP_DIR/venv" ||
    die "could not create a virtualenv, install python3-venv"

"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt" ||
    die "dependency install failed, openwakeword needs a recent Python"

if [ ! -f "$ENV_FILE" ]; then
    (
        umask 077
        cat >"$ENV_FILE" <<'EOF'
# Credentials and device choice for the Jait voice satellite.
JAIT_URL=http://192.168.178.60:8000
JAIT_USER=jakob
JAIT_PASSWORD=change-me
# JAIT_TOKEN=
# JAIT_WAKE_MODEL=okay_computer
# JAIT_INPUT_DEVICE=1
# JAIT_OUTPUT_DEVICE=0
EOF
    )
    chmod 600 "$ENV_FILE"
    echo "wrote $ENV_FILE, set the password (and devices if needed)"
fi

install -m 644 "$HERE/jait-satellite.service" "$UNIT_FILE"
systemctl daemon-reload

if grep -q '^JAIT_PASSWORD=change-me' "$ENV_FILE"; then
    systemctl enable jait-satellite.service
    echo "unit enabled but not started. After editing $ENV_FILE run:"
    echo "  systemctl start jait-satellite && journalctl -fu jait-satellite"
    exit 0
fi

systemctl enable --now jait-satellite.service
echo "jait-satellite is running, follow it with: journalctl -fu jait-satellite"
