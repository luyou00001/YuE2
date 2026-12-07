#!/bin/bash
# Open the H200 panel at http://127.0.0.1:8765 on a Mac (or any Linux desktop).
# Same job as open_h200_panel.ps1.
#
# 1. Stops an ssh tunnel that listens on local port 8765 or 8766 (for example the tunnel
#    to the V100 view server). Nothing on any server is stopped. A listener that is not
#    ssh is left alone and reported.
# 2. Opens an SSH tunnel: local 127.0.0.1:8765 -> port 8765 on the H200. Host, ssh port
#    and user come from public/h200_server.json.
# 3. Opens the browser. Panel login: user sun, password sun123.
#
# Usage:
#   ./open_h200_panel.sh
#   ./open_h200_panel.sh -H 47.82.163.12 -p 31399      override the H200 address or ssh port
#   ./open_h200_panel.sh -i ~/.ssh/key.pem             use a private key
#   ./open_h200_panel.sh -l 8770                       use another local port
#
# The tunnel runs in this window. Ctrl+C closes it.
# First time only: chmod +x open_h200_panel.sh
# To go back to the V100 panel, start its tunnel again (open_panel_tunnel.ps1 is for Windows;
# on a Mac run: ssh -N -i <key> -p <port> -L 8765:127.0.0.1:8765 ma-user@<host>).

set -u
cd "$(dirname "$0")" || exit 1

LOCAL_PORT=8765
REMOTE_HOST=""
REMOTE_PORT=""
KEY=""

while getopts "H:p:i:l:h" opt; do
  case "$opt" in
    H) REMOTE_HOST="$OPTARG" ;;
    p) REMOTE_PORT="$OPTARG" ;;
    i) KEY="$OPTARG" ;;
    l) LOCAL_PORT="$OPTARG" ;;
    *) sed -n '2,22p' "$0"; exit 0 ;;
  esac
done

INFO="public/h200_server.json"
if [ ! -f "$INFO" ]; then
  echo "Missing $INFO" >&2
  exit 1
fi

# The file is flat JSON, one "key": "value" per line, so sed is enough (no python needed).
field() {
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$INFO" | head -n 1
}

[ -n "$REMOTE_HOST" ] || REMOTE_HOST="$(field host)"
[ -n "$REMOTE_PORT" ] || REMOTE_PORT="$(field port)"
REMOTE_USER="$(field user)"
[ -n "$REMOTE_USER" ] || REMOTE_USER="sun"
if [ -z "$REMOTE_HOST" ] || [ -z "$REMOTE_PORT" ]; then
  echo "No host or port in $INFO. Pass -H and -p." >&2
  exit 1
fi

stopped=0
for port in 8765 8766 "$LOCAL_PORT"; do
  for pid in $(lsof -nP -t -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u); do
    name="$(ps -p "$pid" -o comm= 2>/dev/null)"
    case "$name" in
      *ssh*)
        kill "$pid" 2>/dev/null && echo "Stopped local ssh pid $pid on port $port" && stopped=1
        ;;
      *)
        echo "Port $port is used by '$name' (pid $pid), not ssh. Left alone." >&2
        ;;
    esac
  done
done
[ "$stopped" = 1 ] && sleep 1
[ "$stopped" = 0 ] && echo "No local ssh tunnel was listening on 8765 or 8766."

if lsof -nP -iTCP:"$LOCAL_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Local port $LOCAL_PORT is still busy. Close what uses it or pass -l <other port>." >&2
  exit 1
fi

SSH_ARGS=(-N -p "$REMOTE_PORT"
  -o ExitOnForwardFailure=yes
  -o ServerAliveInterval=15
  -o ServerAliveCountMax=4
  -o StrictHostKeyChecking=no
  -L "${LOCAL_PORT}:127.0.0.1:8765")
[ -n "$KEY" ] && SSH_ARGS+=(-i "$KEY")
SSH_ARGS+=("${REMOTE_USER}@${REMOTE_HOST}")

URL="http://127.0.0.1:${LOCAL_PORT}/"
echo "Tunnel: 127.0.0.1:${LOCAL_PORT} -> ${REMOTE_HOST} port 8765 (ssh port ${REMOTE_PORT}, user ${REMOTE_USER})"
echo "Open ${URL}   login sun / sun123"
echo "Keep this window open. Ctrl+C closes the tunnel."

opener=""
if command -v open >/dev/null 2>&1; then
  opener="open"
elif command -v xdg-open >/dev/null 2>&1; then
  opener="xdg-open"
fi
if [ -n "$opener" ]; then
  ( sleep 5; "$opener" "$URL" >/dev/null 2>&1 ) &
fi

ssh "${SSH_ARGS[@]}"
code=$?
echo "Tunnel closed (ssh exit code ${code})."
exit "$code"
