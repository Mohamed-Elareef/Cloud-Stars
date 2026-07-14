#!/usr/bin/env bash
#
# Build + (re)run the LinkedIn Session MCP container on the host that runs the
# desktop/GUI Chrome. Run this ON the server (as the user whose Chrome profile
# you want to mirror — here: root).
#
# This is a LinkedIn-specific sibling of chrome-session-mcp: same session-sync /
# stealth / noVNC base, but the tool surface is LinkedIn-only (read inbox, read a
# conversation, get a profile URL from a thread, read a profile, and a guarded
# send). The heavy part (Chrome) is launched lazily on first tool call and closed
# automatically after IDLE_SHUTDOWN_S of inactivity, so an idle container costs
# almost nothing — that's why it can share the box with the other MCPs without
# hanging the server. The container process itself stays up so the endpoint is
# always reachable; there is no manual start/stop tool by design.
#
set -euo pipefail

# ---- config (override via env) ------------------------------------------- #
IMAGE="${IMAGE:-linkedin-session-mcp}"
CONTAINER="${CONTAINER:-linkedin-session-mcp}"
PORT="${PORT:-8770}"
# Bind address for the published port. We do NOT want it on a public interface.
# Default: the docker bridge gateway (e.g. 172.17.0.1) so a reverse proxy running
# in another container (Traefik/nginx) can reach it over the bridge, while it
# stays off the host's public interfaces. Falls back to 127.0.0.1 if the gateway
# can't be detected. Set BIND=0.0.0.0 only for quick direct local testing.
BRIDGE_GW="$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}' 2>/dev/null || true)"
BIND="${BIND:-${BRIDGE_GW:-127.0.0.1}}"
VIEW_PORT="${VIEW_PORT:-6082}"
HOST_PROFILE_DIR="${HOST_PROFILE_DIR:-/root/.config/google-chrome}"
DATA_DIR="${DATA_DIR:-/opt/linkedin-mcp}"
# 0 = don't auto re-pull the desktop profile's cookies (which would overwrite a
# login you cleared by hand in the live view). Seed once at first boot only.
SOFT_SYNC_INTERVAL="${SOFT_SYNC_INTERVAL:-0}"
# Close the browser after this many seconds with no tool activity (0 disables).
# The container keeps running; only Chrome is torn down to free RAM.
IDLE_SHUTDOWN_S="${IDLE_SHUTDOWN_S:-900}"

# Human-like behaviour (reduce LinkedIn "please verify" checks). See server.py.
HUMANIZE="${HUMANIZE:-1}"
MIN_ACTION_GAP_S="${MIN_ACTION_GAP_S:-2.5}"
INBOX_CACHE_TTL_S="${INBOX_CACHE_TTL_S:-45}"

# Public base URL (through the reverse proxy) used for screenshot links + live view.
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://mcp.cloudstars.club/linkedin}"
LIVE_VIEW_URL="${LIVE_VIEW_URL:-https://mcp.cloudstars.club/linkedin-view/vnc.html?path=linkedin-view/websockify&autoconnect=1&resize=scale}"
# Telegram bot for pushing screenshots (optional).
TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN:-}"
TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID:-}"
# Anti-detection: locale/timezone (optional). USER_AGENT is derived from the
# real Chrome version inside the container at startup unless you set it here.
USER_AGENT="${USER_AGENT:-}"
LOCALE="${LOCALE:-en-US}"
TIMEZONE="${TIMEZONE:-}"
# Optional residential/mobile proxy.
PROXY_SERVER="${PROXY_SERVER:-}"
PROXY_USERNAME="${PROXY_USERNAME:-}"
PROXY_PASSWORD="${PROXY_PASSWORD:-}"

cd "$(dirname "$0")"

# ---- token: reuse existing, else generate + persist ---------------------- #
mkdir -p "$DATA_DIR"
TOKEN_FILE="$DATA_DIR/token"
if [[ -n "${MCP_TOKEN:-}" ]]; then
    echo "$MCP_TOKEN" > "$TOKEN_FILE"
elif [[ -f "$TOKEN_FILE" ]]; then
    MCP_TOKEN="$(cat "$TOKEN_FILE")"
else
    MCP_TOKEN="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    echo "$MCP_TOKEN" > "$TOKEN_FILE"
fi
chmod 600 "$TOKEN_FILE"

if [[ ! -d "$HOST_PROFILE_DIR" ]]; then
    echo "ERROR: host Chrome profile not found at $HOST_PROFILE_DIR" >&2
    exit 1
fi

echo "==> Building image $IMAGE"
docker build -t "$IMAGE" .

echo "==> (Re)starting container $CONTAINER"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true

# --restart unless-stopped: keep the lightweight server process up so the
# endpoint is always reachable; Chrome itself is what gets torn down on idle.
docker run -d \
    --name "$CONTAINER" \
    --restart unless-stopped \
    --shm-size=2g \
    -p "${BIND}:${PORT}:8770" \
    -p "${BIND}:${VIEW_PORT}:6082" \
    -v "${HOST_PROFILE_DIR}:/host-profile:ro" \
    -v "${DATA_DIR}/profile:/profile" \
    -e "MCP_TOKEN=${MCP_TOKEN}" \
    -e "MCP_PORT=8770" \
    -e "VIEW_PORT=6082" \
    -e "SOFT_SYNC_INTERVAL=${SOFT_SYNC_INTERVAL}" \
    -e "IDLE_SHUTDOWN_S=${IDLE_SHUTDOWN_S}" \
    -e "HUMANIZE=${HUMANIZE}" \
    -e "MIN_ACTION_GAP_S=${MIN_ACTION_GAP_S}" \
    -e "INBOX_CACHE_TTL_S=${INBOX_CACHE_TTL_S}" \
    -e "PUBLIC_BASE_URL=${PUBLIC_BASE_URL}" \
    -e "LIVE_VIEW_URL=${LIVE_VIEW_URL}" \
    -e "TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN}" \
    -e "TELEGRAM_CHAT_ID=${TELEGRAM_CHAT_ID}" \
    -e "USER_AGENT=${USER_AGENT}" \
    -e "LOCALE=${LOCALE}" \
    -e "TIMEZONE=${TIMEZONE}" \
    -e "PROXY_SERVER=${PROXY_SERVER}" \
    -e "PROXY_USERNAME=${PROXY_USERNAME}" \
    -e "PROXY_PASSWORD=${PROXY_PASSWORD}" \
    "$IMAGE"

PUBLIC_URL="${PUBLIC_URL:-https://mcp.cloudstars.club/linkedin}"
cat <<EOF

==========================================================================
 LinkedIn Session MCP is running.
   Container : $CONTAINER  (ports bound to ${BIND}, not public)
   Endpoint  : ${PUBLIC_URL}/mcp
   Health    : ${PUBLIC_URL}/health
   Live view : ${LIVE_VIEW_URL}
   Token     : ${MCP_TOKEN}
   (token saved at ${TOKEN_FILE})
   Idle       : Chrome auto-closes after ${IDLE_SHUTDOWN_S}s of no tool calls.

 Add to Claude Code:
   claude mcp add --transport http linkedin-session \\
       ${PUBLIC_URL}/mcp \\
       --header "Authorization: Bearer ${MCP_TOKEN}"

 Logs:  docker logs -f ${CONTAINER}
==========================================================================
EOF
