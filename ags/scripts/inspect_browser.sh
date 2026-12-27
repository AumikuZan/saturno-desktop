#!/usr/bin/env bash
# ==============================================================================
# inspect_browser.sh
# Browser & GTK Remote Inspection Launcher for AGS
# Features: Chrome DevTools Protocol (CDP) on 127.0.0.1:9222, WebKitGTK, GTK Inspector
# ==============================================================================

set -euo pipefail

# 1. Loopback Host Enforcement (Security Constraint)
# Strictly binds to 127.0.0.1, rejecting wildcard binding (0.0.0.0 / ::)
DEFAULT_HOST="127.0.0.1"
BIND_HOST="${INSPECTOR_HOST:-$DEFAULT_HOST}"

if [[ "$BIND_HOST" == "0.0.0.0" || "$BIND_HOST" == "::" ]]; then
    echo "[SECURITY] Wildcard bind host ($BIND_HOST) rejected. Forcing loopback 127.0.0.1." >&2
    BIND_HOST="127.0.0.1"
elif [[ "$BIND_HOST" == "localhost" ]]; then
    BIND_HOST="127.0.0.1"
fi

# 2. Port Validation (default: 9222, must be > 1024 and <= 65535)
RAW_PORT="${INSPECTOR_PORT:-9222}"
if [[ ! "$RAW_PORT" =~ ^[0-9]+$ ]] || [ "$RAW_PORT" -le 1024 ] || [ "$RAW_PORT" -gt 65535 ]; then
    PORT=9222
else
    PORT="$RAW_PORT"
fi

print_help() {
    cat << EOF
==============================================================================
AGS Browser & Remote Inspection Utility
Target: http://$BIND_HOST:$PORT
==============================================================================

Usage: $(basename "$0") [OPTIONS] [COMMAND]

COMMANDS:
  status                   Check if inspector port $PORT is available or occupied (default)
  chromium                 Launch Chromium with remote debugging on $BIND_HOST:$PORT
  webkit                   Launch AGS with WebKitGTK remote inspector server on $BIND_HOST:$PORT
  gtk                      Launch AGS with native interactive GTK inspector (ags -i)
  version                  Query Chrome DevTools Protocol /json/version endpoint

OPTIONS:
  -p, --port <port>        Specify inspection port (default: 9222, range: 1025-65535)
  -h, --help               Display this help documentation and exit

ENVIRONMENT VARIABLES:
  INSPECTOR_PORT           Override target port (default: 9222, privileged <1024 falls back to 9222)
  INSPECTOR_HOST           Target bind host (strictly forced to 127.0.0.1 for security)

INSPECTION PROTOCOLS & EXAMPLES:
  1. Chrome DevTools Protocol (CDP):
     Launch Chromium connected to DevTools port 9222:
     chromium --remote-debugging-port=$PORT --user-data-dir="/tmp/chromium_debug_profile" "http://$BIND_HOST:$PORT/json/version"

  2. WebKitGTK Remote Inspector:
     Launch AGS with WebKitGTK inspector server bound to 127.0.0.1:9222:
     WEBKIT_INSPECTOR_SERVER="127.0.0.1:$PORT" ags

  3. Native GTK Inspector:
     Launch AGS with interactive GTK widget debugger:
     ags -i
     (or GTK_DEBUG=interactive ags)

  4. Query Status:
     curl -s --connect-timeout 1 http://127.0.0.1:$PORT/json/version
EOF
}

check_port_occupied() {
    local target_port="$1"
    if command -v nc >/dev/null 2>&1; then
        if nc -z -w 1 "$BIND_HOST" "$target_port" 2>/dev/null; then
            return 0 # Occupied
        fi
    elif command -v ss >/dev/null 2>&1; then
        if ss -tulpn 2>/dev/null | grep -q ":$target_port "; then
            return 0
        fi
    elif command -v lsof >/dev/null 2>&1; then
        if lsof -i :"$target_port" >/dev/null 2>&1; then
            return 0
        fi
    fi
    return 1 # Free / Offline
}

cmd_status() {
    echo "[inspect_browser] Checking inspector status on $BIND_HOST:$PORT..."
    if check_port_occupied "$PORT"; then
        echo "[STATUS] Port $PORT is OCCUPIED by an active process on $BIND_HOST."
        if command -v curl >/dev/null 2>&1; then
            echo "[STATUS] Querying http://$BIND_HOST:$PORT/json/version..."
            RESPONSE=$(curl -s --connect-timeout 1 "http://$BIND_HOST:$PORT/json/version" 2>/dev/null || true)
            if [ -n "$RESPONSE" ]; then
                echo "$RESPONSE"
            else
                echo "[STATUS] Port responded to TCP probe, but /json/version is not returning CDP JSON."
            fi
        fi
        return 0
    else
        echo "[STATUS] Port $PORT is OFFLINE / AVAILABLE for new inspection session."
        return 0
    fi
}

cmd_version() {
    if ! command -v curl >/dev/null 2>&1; then
        echo "[ERROR] curl is required to query /json/version" >&2
        exit 1
    fi
    echo "[inspect_browser] Fetching http://$BIND_HOST:$PORT/json/version..."
    curl -s --connect-timeout 2 "http://$BIND_HOST:$PORT/json/version" || {
        echo "[STATUS] Inspector offline on $BIND_HOST:$PORT (exit code: $?)" >&2
        return 0
    }
}

cmd_chromium() {
    if check_port_occupied "$PORT"; then
        echo "[WARNING] Port $PORT is already in use by another process." >&2
    fi

    PROFILE_DIR="/tmp/chromium_debug_profile"
    mkdir -p "$PROFILE_DIR"

    CHROMIUM_BIN=""
    for bin in chromium google-chrome-stable google-chrome brave-browser; do
        if command -v "$bin" >/dev/null 2>&1; then
            CHROMIUM_BIN="$bin"
            break
        fi
    done

    if [ -z "$CHROMIUM_BIN" ]; then
        echo "[ERROR] Neither chromium nor chrome binary found in PATH." >&2
        echo "Command line would be:"
        echo "chromium --remote-debugging-port=$PORT --user-data-dir=\"$PROFILE_DIR\" \"http://$BIND_HOST:$PORT/json/version\""
        exit 1
    fi

    echo "[inspect_browser] Launching $CHROMIUM_BIN with --remote-debugging-port=$PORT..."
    exec "$CHROMIUM_BIN" \
        --remote-debugging-port="$PORT" \
        --user-data-dir="$PROFILE_DIR" \
        "http://$BIND_HOST:$PORT/json/version"
}

cmd_webkit() {
    if check_port_occupied "$PORT"; then
        echo "[WARNING] Port $PORT is already in use by another process." >&2
    fi

    echo "[inspect_browser] Launching AGS with WEBKIT_INSPECTOR_SERVER=\"$BIND_HOST:$PORT\"..."
    export WEBKIT_INSPECTOR_SERVER="$BIND_HOST:$PORT"
    exec ags "$@"
}

cmd_gtk() {
    echo "[inspect_browser] Launching AGS with interactive GTK inspector (ags -i)..."
    exec ags -i "$@"
}

# Parse command line flags
COMMAND=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            print_help
            exit 0
            ;;
        -p|--port)
            if [[ -n "${2:-}" && "$2" =~ ^[0-9]+$ ]] && [ "$2" -gt 1024 ] && [ "$2" -le 65535 ]; then
                PORT="$2"
                shift 2
            else
                echo "[WARNING] Invalid port '${2:-}'. Using default $PORT." >&2
                shift 2
            fi
            ;;
        status|check)
            COMMAND="status"
            shift
            ;;
        version|cdp)
            COMMAND="version"
            shift
            ;;
        chromium|chrome)
            COMMAND="chromium"
            shift
            ;;
        webkit)
            COMMAND="webkit"
            shift
            ;;
        gtk|interactive)
            COMMAND="gtk"
            shift
            ;;
        *)
            echo "Unknown option or command: $1" >&2
            print_help
            exit 1
            ;;
    esac
done

case "$COMMAND" in
    chromium)
        cmd_chromium
        ;;
    webkit)
        cmd_webkit
        ;;
    gtk)
        cmd_gtk
        ;;
    version)
        cmd_version
        ;;
    status|"")
        cmd_status
        ;;
esac
