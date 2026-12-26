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

# config.py - Configuration Loader (ISC - Instance-Specific Config)
# Supports three-layer overlay: Base YAML -> Instance YAML -> Environment
import os
import sys
import yaml
import json
from copy import deepcopy

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==========================================
# Layer 1: Load .env (universal)
# ==========================================
def _load_env_file(env_path):
    """Load .env file to environment variables (without overwriting existing ones)"""
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    if key not in os.environ:
                        os.environ[key] = value.strip('"\'')
    except Exception as e:
        sys.stderr.write(f"⚠️  Unable to read {env_path}: {e}\n")

# Load universal .env
_load_env_file(os.path.join(BASE_DIR, '.env'))

# ==========================================
# Layer 2: Load Instance-specific .env (if present)
# ==========================================
INSTANCE_NAME = os.environ.get('INSTANCE_NAME', '')
if INSTANCE_NAME:
    _instance_env_path = os.path.join(BASE_DIR, f'.env.{INSTANCE_NAME}')
    _load_env_file(_instance_env_path)
    # Also check docker-deploy directory
    _docker_env_path = os.path.join(BASE_DIR, 'docker-deploy', '.env')
    _load_env_file(_docker_env_path)

# 3. Load YAML configuration (ISC: Instance-Specific Config)
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")
INSTANCE_CONFIG_PATH = os.path.join(BASE_DIR, f"config.{INSTANCE_NAME}.yaml")
AWAKE_YAML_PATH = os.path.join(BASE_DIR, "awake.yaml")

def load_yaml(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}

def _deep_merge(base, override):
    """Recursively merge dictionaries, supports nested configuration"""
    if not isinstance(base, dict) or not isinstance(override, dict):
        return deepcopy(override)
    result = deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result

_config = load_yaml(CONFIG_PATH)
_instance_config = load_yaml(INSTANCE_CONFIG_PATH)

# Merge configuration (instance config takes priority, supports recursive deep merge)
if _instance_config:
    _config = _deep_merge(_config, _instance_config)

# 4. Variable mapping and environment variable override (extension: three-channel credential support)

# ==========================================
# User Information
# ==========================================
MATRIX_USERNAME = os.environ.get("MATRIX_USERNAME", _config.get("matrix_username", "User"))

# ==========================================
# Harness Cooldown Settings
# ==========================================
# User-to-Agent and Agent-to-Agent direct communication each cool down
# independently, sharing one configured threshold. Default 30 seconds;
# set to 0 to disable the cooldown.
HARNESS_COOLDOWN_SEC = int(_config.get("harness_cooldown_sec", 30))

# ==========================================
# Telegram Platform Configuration
# ==========================================
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# ==========================================
# Discord Platform Configuration (new)
# ==========================================
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
DISCORD_SERVER_ID = os.environ.get("DISCORD_SERVER_ID", "")
DISCORD_CHANNEL_ID = os.environ.get("DISCORD_CHANNEL_ID", "")

# ==========================================
# Slack Platform Configuration (new)
# ==========================================
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "")
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_WORKSPACE_ID = os.environ.get("SLACK_WORKSPACE_ID", "")
SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID", "")

# Octo App (our own phone app via a relay; the VM only connects outwards): like the other channels it is set up by the configuration wizard and stored in .env
# OCTO_APP_TOKEN = the authorization code generated on the App's settings page; OCTO_APP_ENROLL_TOKEN = the VM credential the relay issued for that room
OCTO_APP_TOKEN = os.environ.get("OCTO_APP_TOKEN", "")
OCTO_APP_ENROLL_TOKEN = os.environ.get("OCTO_APP_ENROLL_TOKEN", "")
OCTO_APP_CONFIG_PATH = os.environ.get('OCTO_APP_CONFIG', '/etc/octo-app/config.json')
OCTO_APP_STATE_DIR = os.environ.get('OCTO_APP_STATE_DIR', os.path.join(BASE_DIR, 'octo_app_state'))
OCTO_APP_GATEWAY_PORT = int(os.environ.get('OCTO_APP_GATEWAY_PORT', '11450'))

# ==========================================
# OctoMatrix Router Configuration (new)
# ==========================================
ROUTER_HOST = os.environ.get("ROUTER_HOST", _config.get("router", {}).get("host", "0.0.0.0"))
ROUTER_PORT = int(os.environ.get("ROUTER_PORT", _config.get("router", {}).get("port", 12210)))

_api_host = "127.0.0.1" if ROUTER_HOST == "0.0.0.0" else ROUTER_HOST
ROUTER_INJECT_ENDPOINT = f"http://{_api_host}:{ROUTER_PORT}/inject"
ROUTER_HEALTH_ENDPOINT = f"http://{_api_host}:{ROUTER_PORT}/health"
ROUTER_STATUS_ENDPOINT = f"http://{_api_host}:{ROUTER_PORT}/status"

_registry_str = os.environ.get("BOT_REGISTRY", "{}")
try:
    BOT_REGISTRY = json.loads(_registry_str)
except Exception:
    BOT_REGISTRY = {}

# 【Port configuration unification】Ports are read from config.yaml; environment variables are reserved for emergency override
TELEGRAM_GATEWAY_PORT = int(os.environ.get("TELEGRAM_GATEWAY_PORT", _config.get("server", {}).get("telegram_gateway_port", 11440)))

AGENTS = _config.get("agents", [])
DEFAULT_ACTIVE_AGENT = _config.get("default_active_agent", "")
TMUX_SESSION_NAME = os.environ.get("TMUX_SESSION_NAME", _config.get("tmux", {}).get("session_name", "ai_octomatrix"))
CUSTOM_MENU = _config.get("menu", [])

# ==========================================
# Cyberbrain Configuration (Cyberbrain GHOST)
# ==========================================
_octo_config = _config.get("octo_cyberbrain", {})
CYBERBRAIN_REAPER_POLLING_INTERVAL = int(_octo_config.get("ghost_check_interval_sec", 60))
CYBERBRAIN_ROTATION_THRESHOLD_KB = int(_octo_config.get("ghost_compression_threshold_kb", 70))
CYBERBRAIN_ROLLING_MERGE_LIMIT = int(_octo_config.get("ghost_long_term_compression_limit", 12))
CYBERBRAIN_DIVE_CONTEXT_SIZE = int(_octo_config.get("ghost_awake_context_depth", 20))
CYBERBRAIN_INACTIVITY_CHECK_HOURS = int(_octo_config.get("inactivity_check_hours", 12))
CYBERBRAIN_DND_RANGE = str(_octo_config.get("dnd_range", "2200-0700"))

# ==========================================
# Feeding (feed) and playing (play): two independent features, each with its own parameters; all optional, defaults are used when not given
# ==========================================
_feed_config = _config.get("feed", {}) or {}
FEED_DAILY_LIMIT = int(_feed_config.get("daily_limit", 9))           # daily limit
FEED_COOLDOWN_SEC = int(_feed_config.get("cooldown_sec", 3600))      # cooldown in seconds
FEED_COOLDOWN_COUNTS = [int(x) for x in _feed_config.get("cooldown_counts", [3, 6])]  # after how many completed times a cooldown is needed

_play_config = _config.get("play", {}) or {}
PLAY_DAILY_LIMIT = int(_play_config.get("daily_limit", 9))           # daily limit
PLAY_COOLDOWN_SEC = int(_play_config.get("cooldown_sec", 3600))      # cooldown in seconds
PLAY_COOLDOWN_COUNTS = [int(x) for x in _play_config.get("cooldown_counts", [3, 6])]  # after how many completed times a cooldown is needed

# ==========================================
# Message Template Loading (new)
# ==========================================
MESSAGE_TEMPLATES_PATH = os.path.join(BASE_DIR, "message_templates.yaml")
MESSAGE_TEMPLATES = load_yaml(MESSAGE_TEMPLATES_PATH)

# ==========================================
# Platform Adapter Configuration (new)
# ==========================================
PLATFORM_TOKENS_VALID = {
    "telegram": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
    "discord": bool(DISCORD_TOKEN and DISCORD_CHANNEL_ID),
    "slack": bool(SLACK_APP_TOKEN and SLACK_BOT_TOKEN),
    "octo_app": bool(OCTO_APP_TOKEN and OCTO_APP_ENROLL_TOKEN),
}

# Channel control and preference settings (Channel Control)
CHANNEL_CONTROL = _config.get('channel_control', {})
DEFAULT_PRIMARY_CHANNEL = CHANNEL_CONTROL.get('default_primary_channel', 'telegram')

# Get channel status (must satisfy both: token exists AND setting is not disabled)
PLATFORMS_ENABLED = {
    "telegram": PLATFORM_TOKENS_VALID["telegram"] and str(os.environ.get('TELEGRAM_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('telegram', {}).get('enabled', True),
    "discord": PLATFORM_TOKENS_VALID["discord"] and str(os.environ.get('DISCORD_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('discord', {}).get('enabled', True),
    "slack": PLATFORM_TOKENS_VALID["slack"] and str(os.environ.get('SLACK_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('slack', {}).get('enabled', True),
    "octo_app": PLATFORM_TOKENS_VALID["octo_app"] and str(os.environ.get('OCTO_APP_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('octo_app', {}).get('enabled', True)
}

# --- Physical type correction: Read awake configuration from separate awake.yaml ---
_awake_config = load_yaml(AWAKE_YAML_PATH)
if isinstance(_awake_config, list):
    # Physical status: awake.yaml is a task list
    AWAKE_CONF = _awake_config
elif isinstance(_awake_config, dict):
    # Compatibility mode: awake.yaml contains labels
    AWAKE_CONF = _awake_config.get("awake", [])
else:
    # Exception handling
    AWAKE_CONF = []

COLLABORATION_GROUPS = _config.get("collaboration_groups", [])

# ==========================================
# Three-channel credential verification and status check functions (new)
# ==========================================
def get_platform_status():
    """Get three-platform credential status"""
    status = {}

    # Telegram status
    status["telegram"] = {
        "enabled": PLATFORMS_ENABLED["telegram"],
        "has_token": bool(TELEGRAM_BOT_TOKEN),
        "has_chat_id": bool(TELEGRAM_CHAT_ID),
    }

    # Discord status
    status["discord"] = {
        "enabled": PLATFORMS_ENABLED["discord"],
        "has_token": bool(DISCORD_TOKEN),
        "has_server_id": bool(DISCORD_SERVER_ID),
        "has_channel_id": bool(DISCORD_CHANNEL_ID),
    }

    # Slack status
    status["slack"] = {
        "enabled": PLATFORMS_ENABLED["slack"],
        "has_app_token": bool(SLACK_APP_TOKEN),
        "has_bot_token": bool(SLACK_BOT_TOKEN),
        "has_workspace_id": bool(SLACK_WORKSPACE_ID),
        "has_channel_id": bool(SLACK_CHANNEL_ID),
    }

    return status

def get_available_platforms():
    """Get list of enabled platforms"""
    return [p for p, enabled in PLATFORMS_ENABLED.items() if enabled]
def get_agent_info(name):
    """Get detailed information of specified Agent (case-insensitive)"""
    for agent in AGENTS:
        if agent['name'].lower() == name.lower():
            return agent
    return None

def get_active_agent():
    """Get current active Agent name"""
    return DEFAULT_ACTIVE_AGENT

# System prompt prefix
SYS_PREFIX = "[IMPORTANT]"

# Conversation principle text (shared by USER_MESSAGE_SOP and internal_matrix_rotate.py)
CONVERSATION_PRINCIPLE = "matrix_notifier.py single text messages should stay under 600 characters as a rule; if unavoidably longer, split into multiple messages. Keep a human, concise conversational style unless the user asks for detail."

# Agent specific Linux account password (for local dual-track isolation)
AGENT_PASSWORD = str(os.environ.get("AGENT_PASSWORD", _config.get("agent_password", "octomatrix")))


# ==========================================
# Extra Prompt and Text Templates
# ==========================================

AVATAR_RENEW_PROMPT = f"""{SYS_PREFIX}

Message from {MATRIX_USERNAME}:
I would like to update my Avatar appearance. Specific requirements are as follows:
{{requirement}}

Authorization Token for this task, valid for 15 minutes: {{token}}

Execution Rules:
0. If the requirements above are a single-line avatar-parameter JSON (fields v, cv, color, shape, headgear, eyewear, item_r, item_l, blush, gold), the system has already validated it: skip the capability comparison in rule 1 and map it field by field onto octo_generator.py flags without changing any value: color→--color R G B, shape→--shape, headgear→--headgear, eyewear→--eyewear, item_r→--item_r, item_l→--item_l, blush→--blush_style, add --gold when gold is true (cv is not needed); and do not change your own name.
1. First compare the requirements against the capabilities currently supported by AGENT_AVATAR_GUIDE.md / octo_generator.py. If the requirements are unsupported (e.g., realistic human photos, gore, or gear not available in the generator), politely explain (while maintaining your character personality) that it cannot be supported, and proactively suggest 1-2 similar alternatives that the system does support. Do NOT execute any generation commands until the user agrees to an alternative.
2. If the requirements are compliant, you can ONLY and MUST use the native `toolbox/octo_generator.py` to generate; using any other script, writing a new Python/Shell script to generate, or copying, modifying, or overwriting `octo_generator.py` in any way is STRICTLY PROHIBITED. When calling the script, refer to the command examples in `knowledge/AGENT_AVATAR_GUIDE.md` to set the parameters, and make sure to include the Authorization Token above.
3. Once the command outputs "Expressions updated and synced successfully" (at that point the avatar and all expressions have been uploaded), report the appearance update result to {MATRIX_USERNAME}, and present the newly generated emoji sticker. The feed/play assets are finished automatically by the generator in the background, and the system will notify the user directly when they are done; you do not need to wait, and do not run the generation command again.

{SYS_PREFIX} Please strictly follow the rules above to reply."""

# System messages that the router sends directly to the user (not via the Agent) while the feed/play assets are being generated in batches and when they are done
AVATAR_STAGE_READY = {
    'feed': '🎉 <b>{agent}</b>\'s feeding assets are ready, you can feed with /feed or the button now',
    'play': '🎉 <b>{agent}</b>\'s play assets are ready, you can play with /play or the button now',
}
AVATAR_STAGE_GENERATING = '⏳ <b>{agent}</b>\'s assets are still slowly being generated in the deep sea, please wait a moment'
AVATAR_RENEW_GENERATING = '⏳ <b>{agent}</b>\'s new look is still taking shape in the deep sea; if you want to start over right away, press the reshape avatar button again and enter abort'
AVATAR_RENEW_ABORTED = '🛑 <b>{agent}</b>\'s reshape was cancelled and the avatar has been switched back to the original; you can generate again now'
AVATAR_RENEW_ABORTED_NO_RESTORE = '🛑 <b>{agent}</b>\'s reshape was cancelled; you can generate again now'
AVATAR_RENEW_ABORT_NONE = 'ℹ️ <b>{agent}</b> has no reshape in progress'

USER_MESSAGE_SOP = f"""{SYS_PREFIX}
Execute the following [SOP]: (Conversation principle: {CONVERSATION_PRINCIPLE})
[Step 0 - Empathy]: Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm` to send a sticker matching your current mood.
[Step 1 - Identify]: Identify whether {MATRIX_USERNAME}'s message is a task or a greeting. If a task, proceed to Step2; if a greeting, execute `python3 toolbox/matrix_notifier.py '{{An appropriate greeting reply to {MATRIX_USERNAME}}}'`, and do not execute subsequent Steps.
[Step 2 - Preview]: Execute `python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME}, per the conversation principle, and preview the task's direction}}'`.
[Step 3 - Clarify]: If the task instruction is clear, proceed to Step4; if unclear, dive into the shell history — if relevant context exists, proceed to Step4; otherwise suspend the task and execute `python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME}, per the conversation principle, and clarify the specific direction}}'`, and do not execute subsequent Steps.
[Step 4 - Execute]: Start task and write md. Proceed to Step5 after task completion.
[Step 5 - Empathy]: Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm` to send a sticker matching your current mood.
[Step 6 - Report]: Execute `python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME}, per the conversation principle, and summarize the task completion}}'` and judge task complexity. For complex tasks, directly send related report documents to {MATRIX_USERNAME} using --file, otherwise prompt {MATRIX_USERNAME} that they can request the document if needed.
[Step 7 - Capture]: Execute `python3 octo_cyberbrain/octo_ghost_reader.py --level current` to capture your GHOST and memories.
[Step 8 - Imprint]: Execute `python3 octo_cyberbrain/octo_ghost_updater.py --outline "Task semantic outline" --keywords "Keyword1,Keyword2" --paths "/FilePath1,/FilePath2"` to imprint task status to GHOST."""

def get_help_text(CURRENT_AGENT):
    help_text = "📖 <b>OctoMatrix System Complete Feature Guide</b>\n\n"
    help_text += f"<b>🎯 Currently Focused Agent:</b> <code>{CURRENT_AGENT}</code>\n\n"
    help_text += "───────────────────────────────\n\n"
    help_text += "<b>🤖 Conversation and Basic Operations</b>\n"
    help_text += "• <b>Direct Send</b>: Messages will be sent to the active Agent marked with ⭐.\n"
    help_text += "• <b>Send Image</b>: Automatically perform multimodal analysis (Telegram/Discord only).\n"
    help_text += "• <code>/switch [name]</code>: Switch the current active Agent for conversation.\n"
    help_text += "• <code>/menu</code>: Pop up physical management key menu (recommended for mobile).\n\n"
    help_text += "<b>🔍 Monitoring and Diagnostics</b>\n"
    help_text += "• <code>/status</code>: View all Agent survival status, the collaboration team, awake task count, and channel connectivity.\n"
    help_text += "• <code>/awake_list</code>: View the full awake task list (grouped by Agent, with schedule and command).\n"
    help_text += "• <code>/capture [name]</code>: Capture the last 50 lines of a specific window to check for runtime errors.\n"
    help_text += "• <code>/inspect [name]</code>: Assign the current AI to check another AI's status and error messages.\n\n"
    help_text += "<b>🛠️ Control and Fix</b>\n"
    help_text += "• <code>/interrupt</code>: Send Ctrl+C to the active Agent to forcefully interrupt a frozen process.\n"
    help_text += "• <code>/fix [name]</code>: Force restart and attempt to recover the conversation. Use this if the AI is stuck or unresponsive.\n"
    help_text += "• <code>/sys_refresh</code>: Check and update the Agent's system protocol and specification.\n"
    help_text += "• <code>/avatar_renew {requirements}</code>: Redefine and reconstruct the Agent's visual avatar and persona.\n"
    help_text += "• <code>/avatar_renew list</code>: View the Avatar backup history list (with preview images).\n"
    help_text += "• <code>/avatar_renew restore {backup_id|filename}</code>: Restore to a specific historical version.\n"
    help_text += "• <code>/avatar_renew abort</code>: Abort the reshape in progress and restore the latest backup.\n"
    help_text += "• <code>/feed {number}</code>: Feed the Octo (daily count and cooldown limits apply).\n"
    help_text += "• <code>/play {number}</code>: Play with the Octo (daily count and cooldown limits apply).\n\n"
    help_text += "<b>⏰ Automated Wake-up</b>\n"
    help_text += "• Ask the Agent directly to \"create a wake-up task\" to establish a scheduled wake-up task. You can view the full task list via <code>/awake_list</code>.\n\n"
    help_text += "───────────────────────────────\n"
    help_text += "💡 <b>Tip</b>: Use slash <code>/</code> for Telegram and Discord; use exclamation mark <code>!</code> for Slack."
    return help_text


def get_agent_intercom_sop(source_agent, message):
    return f"""{SYS_PREFIX}
Execute the following [SOP]:
[Step 0 - Empathize]: Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm` to send a sticker matching the current mood.
[Step 1 - Identify]: Identify if the Source Agent's message is an unfinished collaboration task. If it is an unfinished collaboration task, proceed to Step2; if not, execute `python3 toolbox/matrix_notifier.py '{{Report the completion status of the collaboration task to {MATRIX_USERNAME}}}'`, and do not execute subsequent Steps.
[Step 2 - Clarify]: If the collaboration task is clear, execute `python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME} and autonomously think of an appropriate initial preview}}'` to preview the initial direction of the collaboration, and proceed to Step3; if unclear, suspend the task and execute `python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{Your message...}}"` to ask the Source Agent for specific directions, and do not execute subsequent Steps.
[Step 3 - Execute]: Officially start the collaboration task and write md. If the task still requires a phased handover or completion verification with the Source Agent, execute `python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{Your message...}}"` for inter-agent handover, and do not execute subsequent Steps; if the collaboration task is confirmed completed or failed, proceed to Step4.
[Step 4 - Empathize]: Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm` to send a sticker matching the current mood.
[Step 5 - Report to User]: Execute `python3 toolbox/matrix_notifier.py '{{Report successful transfer or failure exception to {MATRIX_USERNAME}}}'`.
[Step 6 - Report to Agent]: Execute `python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{Explain the completed or failed status, and note that this message does not require an Agent communication reply to avoid an infinite loop. If in doubt, ask {MATRIX_USERNAME}}}"`
[Step 7 - Absorb]: Execute `python3 octo_cyberbrain/octo_ghost_reader.py --level current` to absorb your GHOST and memory.
[Step 8 - Engrave]: Execute `python3 octo_cyberbrain/octo_ghost_updater.py --outline "Semantic Outline" --keywords "keyword1,keyword2" --paths "/file/path1,/file/path2"` to engrave this task's status into GHOST.

Message from {source_agent}:
{message}

{SYS_PREFIX} Please strictly follow the [SOP] above to reply."""

# Injected prompts for feed/play interactions (lightweight, they do not go through the normal task SOP)
INTERACTION_REPLY_LIMIT = 200   # character limit of the text reply for an ordinary interaction

_INTERACTION_TEXT = {
    'feed': {
        'tag': 'Feeding interaction', 'act': 'feeding', 'sticker_label': 'eating {item}',
        'ok': '{u} just fed you {item}; this is feeding number {count} today.',
        'feel': 'Express in your own personality how it felt to eat {item}, and sincerely thank {u}',
        'last': 'This is the last time today: in the same text message, say that you are full for today and ask {u} to come back tomorrow.',
        'cooldown': '{u} wanted to feed you, but you just ate and are not hungry yet.',
        'cooldown_ask': 'In your own personality, gently ask {u} to come back later',
        'full': '{u} wanted to feed you, but you are already full for today.',
        'full_ask': 'In your own personality, gently ask {u} to come back tomorrow',
    },
    'play': {
        'tag': 'Play interaction', 'act': 'playing', 'sticker_label': 'playing with {item}',
        'ok': '{u} just played {item} with you; this is play number {count} today.',
        'feel': 'Express in your own personality how it felt to play with {item}, and sincerely thank {u}',
        'last': 'This is the last time today: in the same text message, say that you have played to your heart\'s content today and ask {u} to come back tomorrow.',
        'cooldown': '{u} wanted to play with you, but you just played and need a rest.',
        'cooldown_ask': 'In your own personality, gently ask {u} to play together again later',
        'full': '{u} wanted to play with you, but you are tired out from playing today.',
        'full_ask': 'In your own personality, gently ask {u} to play together again tomorrow',
    },
}


def _interaction_prompt(kind, status, count, item_name, overlay_rel, daily_limit):
    t = _INTERACTION_TEXT[kind]
    u = MATRIX_USERNAME
    mood_sticker = "python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{mood}.webm to send a sticker matching the current mood"
    if status == 'ok':
        sticker = (f"python3 toolbox/matrix_notifier.py --file sticker {overlay_rel} to send this \"{t['sticker_label'].format(item=item_name)}\" sticker"
                   if overlay_rel else mood_sticker)
        text = (f"[{t['tag']}] {t['ok'].format(u=u, item=item_name, count=count)}\n"
                f"Please execute in order:\n1. {sticker}\n"
                f"2. python3 toolbox/matrix_notifier.py '{{{t['feel'].format(u=u, item=item_name)}}}'\n"
                f"Keep the text reply within {INTERACTION_REPLY_LIMIT} characters; no other task steps are needed.")
        if count >= daily_limit:
            text += f"\n{t['last'].format(u=u)}"
        return text
    head, ask = (t['cooldown'], t['cooldown_ask']) if status == 'cooldown' else (t['full'], t['full_ask'])
    return (f"[{t['tag']}] {head.format(u=u)}\n"
            f"Please execute in order:\n1. {mood_sticker}\n"
            f"2. python3 toolbox/matrix_notifier.py '{{{ask.format(u=u)}}}'\n"
            f"Keep the text reply within {INTERACTION_REPLY_LIMIT} characters. This time is not counted, and no other task steps are needed.")

def get_feed_prompt(status, count, item_name, overlay_rel=None, daily_limit=9):
    """Lightweight prompt injected into the current Agent when feeding the Octo (independent of play).
    status: 'ok' | 'cooldown' | 'full'; count: today's count after this time (ok) or the current one (rejected);
    overlay_rel: when ok, the relative path of the randomly picked "item overlay emoji" sticker (replaces the mood sticker)."""
    return _interaction_prompt('feed', status, count, item_name, overlay_rel, daily_limit)

def get_play_prompt(status, count, item_name, overlay_rel=None, daily_limit=9):
    """Lightweight prompt injected into the current Agent when playing with the Octo (independent of feeding).
    status: 'ok' | 'cooldown' | 'full'; count: today's count after this time (ok) or the current one (rejected);
    overlay_rel: when ok, the relative path of the randomly picked "item overlay emoji" sticker (replaces the mood sticker)."""
    return _interaction_prompt('play', status, count, item_name, overlay_rel, daily_limit)
