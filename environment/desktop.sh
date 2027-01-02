#!/usr/bin/env bash
set -euo pipefail
if [[ "${OMNIALE_DESKTOP_ACTIVE:-}" == 1 ]]; then
    xdpyinfo >/dev/null
    exec "$@"
fi
export DISPLAY="${DISPLAY:-:99}"
export XDG_RUNTIME_DIR="$(mktemp -d /tmp/omniale-desktop.XXXXXX)"
chmod 700 "$XDG_RUNTIME_DIR"
export XAUTHORITY="$XDG_RUNTIME_DIR/Xauthority"
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(python -c 'import secrets; print(secrets.token_hex(16))')"
Xvfb "$DISPLAY" -screen 0 1920x1080x24 -nolisten tcp -auth "$XAUTHORITY" >&2 &
xvfb_pid=$!
wm_pid=''
cleanup() {
    if [ -n "$wm_pid" ]; then kill "$wm_pid" 2>/dev/null || true; fi
    pulseaudio --kill >/dev/null 2>&1 || true
    kill "$xvfb_pid" 2>/dev/null || true
}
trap cleanup EXIT
for ((attempt = 0; attempt < 100; attempt++)); do
    if xdpyinfo >/dev/null 2>&1; then break; fi
    if ! kill -0 "$xvfb_pid" 2>/dev/null; then exit 1; fi
    sleep 0.1
done
xdpyinfo >/dev/null
openbox >"$XDG_RUNTIME_DIR/openbox.log" 2>&1 &
wm_pid=$!
pulseaudio --start --exit-idle-time=-1 --log-target=stderr
pactl load-module module-null-sink sink_name=omniale_sink >/dev/null
pactl set-default-sink omniale_sink
pactl set-default-source omniale_sink.monitor
export OMNIALE_DESKTOP_ACTIVE=1
"$@"
