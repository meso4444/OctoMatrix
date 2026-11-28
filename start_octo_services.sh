#!/bin/bash
# Copyright 2026 meso4444
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Start Telegram → Octo AI Agents remote control system

set -e

# ==============================================================================
# Environment Initialization: Dynamically locate project root and mount virtual environment
# ==============================================================================
if [ -z "$VIRTUAL_ENV" ]; then
    find_project_root() {
        local dir="$1"
        while [ "$dir" != "/" ]; do
            if [ -f "$dir/install_dependencies.sh" ]; then echo "$dir"; return 0; fi
            dir=$(dirname "$dir")
        done
        return 1
    }
    export PROJECT_ROOT=$(find_project_root "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)")
    if [ -n "$PROJECT_ROOT" ] && [ -f "$PROJECT_ROOT/.venv/bin/activate" ]; then
        source "$PROJECT_ROOT/.venv/bin/activate"
    fi
fi

# Dynamically determine Python executable path (supports Docker global env and Local virtual env)
if [ -n "$PROJECT_ROOT" ] && [ -d "$PROJECT_ROOT/.venv" ]; then
    export PYTHON_CMD="$PROJECT_ROOT/.venv/bin/python3"
else
    export PYTHON_CMD="python3"
fi

# Parse as absolute path
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ----------------------------------------------------
# Intercept OS Stop signal (for macOS launchctl stop)
# ----------------------------------------------------
trap 'echo "Received OS stop signal (SIGTERM/SIGINT), stopping services..."; "$SCRIPT_DIR/stop_octo_services.sh"; exit 0' SIGTERM SIGINT

# ----------------------------------------------------
# Wait for network Ping loop (wait indefinitely to ensure offline boot support)
# ----------------------------------------------------
echo "Checking network connection..."
# Some network environments (corporate firewalls, cloud VPC egress filtering) only allow common
# ports like 443 and block direct connections to external IPs on port 53, which causes a false
# "offline" result here. Use "direct connect on 443" OR "DNS resolution" instead — either succeeding
# is treated as network available.
while ! ( python3 -c "import socket; socket.create_connection(('8.8.8.8', 443), timeout=2)" &>/dev/null || python3 -c "import socket; socket.getaddrinfo('www.google.com', 443)" &>/dev/null ); do
  # Use wait with sleep in the loop so trap can immediately respond to signals
  sleep 5 &
  wait $!
done
echo "Network connected!"

CONFIG_FILE="$SCRIPT_DIR/config.py"
ENV_FILE="$SCRIPT_DIR/.env"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "❌ Configuration file not found: $CONFIG_FILE"
    exit 1
fi

# Load environment variables
if [ -f "$ENV_FILE" ]; then
    set -a
    source "$ENV_FILE"
    set +a
    echo "🔐 Loaded .env"
else
    echo "⚠️  Warning: .env file not found"
fi

# Read configuration
TMUX_SESSION_NAME=$(python3 -c "import sys; sys.path.append('$SCRIPT_DIR'); from config import TMUX_SESSION_NAME; print(TMUX_SESSION_NAME)")

# Create the central log directory (all service logs live here; system account only, so agent accounts cannot read other conversations)
mkdir -p "$SCRIPT_DIR/logs" && chmod 750 "$SCRIPT_DIR/logs" 2>/dev/null || true

echo "🚀 Starting OctoMatrix"
echo "==========================================="

# Kill existing session
if tmux has-session -t "$TMUX_SESSION_NAME" 2>/dev/null; then
    echo "🔄 Killing existing session…"
    tmux kill-session -t "$TMUX_SESSION_NAME"
    sleep 1
fi

# Create main session (specify separate socket file for container isolation)
echo "🧬  Creating tmux session '$TMUX_SESSION_NAME'…"
# Use explicitly specified socket file path to create session (not dependent on TMUX_TMPDIR environment variable)
tmux new-session -d -s "$TMUX_SESSION_NAME" -n "init" -c "$SCRIPT_DIR"

export SCRIPT_DIR
export TMUX_SESSION_NAME

# 1. Initialize Agent environment
echo "🧬  Initializing Agent ecosystem environment…"
python3 "$SCRIPT_DIR/setup_agent_env.py" --all

# 2. Dynamically start Octo AI Agents
echo "🤖 Deploying Octo AI Agents…"


echo "   ✅ All Agents ready"

# Window: MC Router API
echo "🔀 Starting MC Router (message routing hub)…"
tmux new-window -t "$TMUX_SESSION_NAME" -n "router" -c "$SCRIPT_DIR"
tmux send-keys -t "$TMUX_SESSION_NAME:router" "$PYTHON_CMD $SCRIPT_DIR/octo_router.py" C-m
sleep 1
tmux send-keys -t "$TMUX_SESSION_NAME:router" Enter

# Wait for Router to start
sleep 2

# Check platform enabled status and start gateways
python3 << 'EOF'
import sys
import os
import subprocess
import time

script_dir = os.environ['SCRIPT_DIR']
session_name = os.environ['TMUX_SESSION_NAME']
python_exe = os.environ.get('PYTHON_CMD', 'python3')
sys.path.append(script_dir)

try:
    from config import PLATFORMS_ENABLED

    # 1. Telegram
    if PLATFORMS_ENABLED.get('telegram', True):
        print("   📱 Starting Telegram Gateway (Router forwarding)…")
        subprocess.run(['tmux', 'new-window', '-t', session_name, '-n', 'telegram', '-c', script_dir], check=True)
        subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:telegram', f'{python_exe} {script_dir}/telegram_gateway.py', 'Enter'], check=True)
        time.sleep(2)
    else:
        print("   ⚪️ Telegram disabled, skipping startup")

    # 2. Discord
    if PLATFORMS_ENABLED.get('discord', True):
        print("   💻 Starting Discord Gateway (WebSocket mode)…")
        subprocess.run(['tmux', 'new-window', '-t', session_name, '-n', 'discord', '-c', script_dir], check=True)
        subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:discord', f'{python_exe} {script_dir}/discord_gateway.py', 'Enter'], check=True)
        time.sleep(2)
    else:
        print("   ⚪️ Discord disabled, skipping startup")

    # 3. Slack
    if PLATFORMS_ENABLED.get('slack', True):
        print("   ⚡ Starting Slack Gateway (Socket Mode)…")
        subprocess.run(['tmux', 'new-window', '-t', session_name, '-n', 'slack', '-c', script_dir], check=True)
        subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:slack', f'{python_exe} {script_dir}/slack_socket_gateway.py', 'Enter'], check=True)
        time.sleep(2)
    else:
        print("   ⚪️ Slack disabled, skipping startup")

    # 4. Octo App (needs OCTO_APP_TOKEN and OCTO_APP_ENROLL_TOKEN, and OCTO_APP_ENABLED not turned off)
    if PLATFORMS_ENABLED.get('octo_app', False):
        print("   📲 Starting Octo App Gateway (via relay, the VM only connects outwards)…")
        subprocess.run(['tmux', 'new-window', '-t', session_name, '-n', 'octo_app', '-c', script_dir], check=True)
        subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:octo_app', f'{python_exe} {script_dir}/octo_app_gateway.py', 'Enter'], check=True)
        time.sleep(2)

except Exception as e:
    print(f"   ❌ Exception occurred while starting gateways: {e}")
EOF

# Wait for all Gateways to start
sleep 2

# Window: Octo Reaper (Cyberbrain GHOST reaper)
echo "🧠 Starting Cyberbrain GHOST reaper (octo_reaper.py)…"
tmux new-window -t "$TMUX_SESSION_NAME" -n "reaper" -c "$SCRIPT_DIR"
tmux send-keys -t "$TMUX_SESSION_NAME:reaper" "$PYTHON_CMD $SCRIPT_DIR/octo_reaper.py" C-m
sleep 1
tmux send-keys -t "$TMUX_SESSION_NAME:reaper" Enter

# Back to first Agent window
tmux select-window -t "$TMUX_SESSION_NAME:0"

# Send test message
echo "📨 Sending test message to all Agents and requesting identification..."
python3 << 'EOF'
import os
import sys
import subprocess
import time
sys.path.append(os.environ['SCRIPT_DIR'])
try:
    from config import AGENTS, MATRIX_USERNAME, SYS_PREFIX
    session_name = os.environ['TMUX_SESSION_NAME']
    for agent in AGENTS:
        name = agent['name']
        test_msg = f"{SYS_PREFIX} Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm` to send a sticker matching your current mood, then execute `python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME}}}'`"
        agent_dir = os.path.join(os.environ['SCRIPT_DIR'], 'agent_home', name)
        flag_file = os.path.join(agent_dir, 'octo_cyberbrain', '.rotation_flag')
        pending_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_user.txt')
        
        if os.path.exists(flag_file):
            with open(pending_file, 'a', encoding='utf-8') as f:
                if os.path.exists(pending_file) and os.path.getsize(pending_file) > 0:
                    f.write("\n\n")
                f.write(test_msg)
            print(f"   ✓ Queued test message for {name}")
        else:
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{name}', test_msg], check=True)
            time.sleep(0.5)
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{name}', 'Enter'], check=True)
            print(f"   ✓ Test message sent to: {name}")

        time.sleep(5)  # Stagger 5 seconds before injecting into the next agent window to avoid a simultaneous burst
except Exception as e:
    print(f"   ⚠️ Failed to send test message: {e}")
EOF

echo "==========================================="
echo "🎉 OctoMatrix fully deployed!"
echo ""
echo "📋 Execution summary:"
echo "   Session: $TMUX_SESSION_NAME"
echo "   Communication gateways started:"
python3 << 'EOF'
import os
import sys
sys.path.append(os.environ['SCRIPT_DIR'])
try:
    from config import PLATFORMS_ENABLED
    if PLATFORMS_ENABLED.get('telegram', True): print("      📱 Telegram Gateway (Router forwarding)")
    if PLATFORMS_ENABLED.get('discord', True): print("      💻 Discord Gateway (WebSocket + auto-reconnect)")
    if PLATFORMS_ENABLED.get('slack', True): print("      ⚡ Slack Gateway (Socket Mode + auto-reconnect)")
    if not any(PLATFORMS_ENABLED.values()): print("      ⚪️ No communication gateways enabled")
except Exception: pass
EOF
echo "   Hub services started:"
echo "      🔀 MC Router (message normalization + atomic injection)"
echo "      🧠 Octo Reaper (Cyberbrain GHOST reaper)"
echo ""
echo "   All tmux windows:"
tmux list-windows -t "$TMUX_SESSION_NAME" -F "      • Window #{window_index}: #{window_name}"
echo ""
echo "🚀 Attach to session: tmux attach -t $TMUX_SESSION_NAME"
echo ""
echo "✅ Verification steps:"
echo "   1. tmux attach -t $TMUX_SESSION_NAME"
echo "   2. Check router window: curl http://localhost:12210/health"
echo "   3. Send message in Telegram/Discord/Slack and verify router logs"
