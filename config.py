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
# 支援三層疊加：Base YAML -> Instance YAML -> Environment
import os
import sys
import yaml
import json
from copy import deepcopy

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==========================================
# 第一層: 載入 .env (通用)
# ==========================================
def _load_env_file(env_path):
    """載入 .env 檔案到環境變數 (不覆蓋已存在的)"""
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
        sys.stderr.write(f"⚠️  無法讀取 {env_path}: {e}\n")

# 載入通用 .env
_load_env_file(os.path.join(BASE_DIR, '.env'))

# ==========================================
# 第二層: 載入 Instance 專屬 .env (如果有)
# ==========================================
INSTANCE_NAME = os.environ.get('INSTANCE_NAME', '')
if INSTANCE_NAME:
    _instance_env_path = os.path.join(BASE_DIR, f'.env.{INSTANCE_NAME}')
    _load_env_file(_instance_env_path)
    # 也檢查 docker-deploy 目錄
    _docker_env_path = os.path.join(BASE_DIR, 'docker-deploy', '.env')
    _load_env_file(_docker_env_path)

# 3. 載入 YAML 配置 (ISC: Instance-Specific Config)
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")
INSTANCE_CONFIG_PATH = os.path.join(BASE_DIR, f"config.{INSTANCE_NAME}.yaml")
AWAKE_YAML_PATH = os.path.join(BASE_DIR, "awake.yaml")

def load_yaml(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}

def _deep_merge(base, override):
    """遞迴合併字典，支援巢狀配置"""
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

# 合併配置 (實例配置優先，支援遞迴深層合併)
if _instance_config:
    _config = _deep_merge(_config, _instance_config)

# 4. 變數映射與環境變數覆蓋 (擴展：三通道憑證支援)

# ==========================================
# 使用者資訊
# ==========================================
MATRIX_USERNAME = os.environ.get("MATRIX_USERNAME", _config.get("matrix_username", "User"))

# ==========================================
# Harness Cooldown 設定
# ==========================================
# 用戶對 Agent、Agent 對 Agent 兩條直接通訊線各自獨立冷卻，秒數統一設定；
# 預設 30 秒，設為 0 可關閉冷卻機制。
HARNESS_COOLDOWN_SEC = int(_config.get("harness_cooldown_sec", 30))

# ==========================================
# Telegram 平臺配置
# ==========================================
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# ==========================================
# Discord 平臺配置 (新增)
# ==========================================
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
DISCORD_SERVER_ID = os.environ.get("DISCORD_SERVER_ID", "")
DISCORD_CHANNEL_ID = os.environ.get("DISCORD_CHANNEL_ID", "")

# ==========================================
# Slack 平臺配置 (新增)
# ==========================================
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "")
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_WORKSPACE_ID = os.environ.get("SLACK_WORKSPACE_ID", "")
SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID", "")

# Octo App(自家手機 App,經中繼;VM 只往外連):與其他通道一樣由設定精靈寫進 .env
# OCTO_APP_TOKEN = App 設定頁產生的授權碼;OCTO_APP_ENROLL_TOKEN = 中繼為該房間簽發的 VM 憑證碼
OCTO_APP_TOKEN = os.environ.get("OCTO_APP_TOKEN", "")
OCTO_APP_ENROLL_TOKEN = os.environ.get("OCTO_APP_ENROLL_TOKEN", "")
OCTO_APP_CONFIG_PATH = os.environ.get('OCTO_APP_CONFIG', '/etc/octo-app/config.json')
OCTO_APP_STATE_DIR = os.environ.get('OCTO_APP_STATE_DIR', os.path.join(BASE_DIR, 'octo_app_state'))
OCTO_APP_GATEWAY_PORT = int(os.environ.get('OCTO_APP_GATEWAY_PORT', '11450'))

# ==========================================
# OctoMatrix Router 配置 (新增)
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

# 【Port 配置統一化】Port 從 config.yaml 讀取，環境變量保留作緊急覆蓋用
TELEGRAM_GATEWAY_PORT = int(os.environ.get("TELEGRAM_GATEWAY_PORT", _config.get("server", {}).get("telegram_gateway_port", 11440)))

AGENTS = _config.get("agents", [])
DEFAULT_ACTIVE_AGENT = _config.get("default_active_agent", "")
TMUX_SESSION_NAME = os.environ.get("TMUX_SESSION_NAME", _config.get("tmux", {}).get("session_name", "ai_octomatrix"))
CUSTOM_MENU = _config.get("menu", [])

# ==========================================
# 電子腦配置 (Cyberbrain GHOST)
# ==========================================
_octo_config = _config.get("octo_cyberbrain", {})
CYBERBRAIN_REAPER_POLLING_INTERVAL = int(_octo_config.get("ghost_check_interval_sec", 60))
CYBERBRAIN_ROTATION_THRESHOLD_KB = int(_octo_config.get("ghost_compression_threshold_kb", 70))
CYBERBRAIN_ROLLING_MERGE_LIMIT = int(_octo_config.get("ghost_long_term_compression_limit", 12))
CYBERBRAIN_DIVE_CONTEXT_SIZE = int(_octo_config.get("ghost_awake_context_depth", 20))
CYBERBRAIN_INACTIVITY_CHECK_HOURS = int(_octo_config.get("inactivity_check_hours", 12))
CYBERBRAIN_DND_RANGE = str(_octo_config.get("dnd_range", "2200-0700"))

# ==========================================
# 餵食 (feed) 與玩耍 (play)：兩個獨立功能，參數各自設定，皆為選填，未給用預設值
# ==========================================
_feed_config = _config.get("feed", {}) or {}
FEED_DAILY_LIMIT = int(_feed_config.get("daily_limit", 9))           # 每日上限
FEED_COOLDOWN_SEC = int(_feed_config.get("cooldown_sec", 3600))      # 冷卻秒數
FEED_COOLDOWN_COUNTS = [int(x) for x in _feed_config.get("cooldown_counts", [3, 6])]  # 已完成幾次時需要冷卻

_play_config = _config.get("play", {}) or {}
PLAY_DAILY_LIMIT = int(_play_config.get("daily_limit", 9))           # 每日上限
PLAY_COOLDOWN_SEC = int(_play_config.get("cooldown_sec", 3600))      # 冷卻秒數
PLAY_COOLDOWN_COUNTS = [int(x) for x in _play_config.get("cooldown_counts", [3, 6])]  # 已完成幾次時需要冷卻

# ==========================================
# 消息模板加載 (新增)
# ==========================================
MESSAGE_TEMPLATES_PATH = os.path.join(BASE_DIR, "message_templates.yaml")
MESSAGE_TEMPLATES = load_yaml(MESSAGE_TEMPLATES_PATH)

# ==========================================
# 平臺適配器配置 (新增)
# ==========================================
PLATFORM_TOKENS_VALID = {
    "telegram": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
    "discord": bool(DISCORD_TOKEN and DISCORD_CHANNEL_ID),
    "slack": bool(SLACK_APP_TOKEN and SLACK_BOT_TOKEN),
    "octo_app": bool(OCTO_APP_TOKEN and OCTO_APP_ENROLL_TOKEN),
}

# 通道控制與偏好設定 (Channel Control)
CHANNEL_CONTROL = _config.get('channel_control', {})
DEFAULT_PRIMARY_CHANNEL = CHANNEL_CONTROL.get('default_primary_channel', 'telegram')

# 獲取通道狀態 (必須同時滿足: Token 存在 且 設定未禁用)
PLATFORMS_ENABLED = {
    "telegram": PLATFORM_TOKENS_VALID["telegram"] and str(os.environ.get('TELEGRAM_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('telegram', {}).get('enabled', True),
    "discord": PLATFORM_TOKENS_VALID["discord"] and str(os.environ.get('DISCORD_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('discord', {}).get('enabled', True),
    "slack": PLATFORM_TOKENS_VALID["slack"] and str(os.environ.get('SLACK_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('slack', {}).get('enabled', True),
    "octo_app": PLATFORM_TOKENS_VALID["octo_app"] and str(os.environ.get('OCTO_APP_ENABLED', 'true')).lower() == 'true' and CHANNEL_CONTROL.get('octo_app', {}).get('enabled', True)
}

# --- 物理類型修正：從分離的 awake.yaml 讀取喚醒配置 ---
_awake_config = load_yaml(AWAKE_YAML_PATH)
if isinstance(_awake_config, list):
    # 物理現狀：awake.yaml 是任務清單
    AWAKE_CONF = _awake_config
elif isinstance(_awake_config, dict):
    # 相容模式：awake.yaml 包含標籤
    AWAKE_CONF = _awake_config.get("awake", [])
else:
    # 異常處理
    AWAKE_CONF = []

COLLABORATION_GROUPS = _config.get("collaboration_groups", [])

# ==========================================
# 三通道憑證驗證與狀態檢查函數 (新增)
# ==========================================
def get_platform_status():
    """取得三平臺憑證狀態"""
    status = {}

    # Telegram 狀態
    status["telegram"] = {
        "enabled": PLATFORMS_ENABLED["telegram"],
        "has_token": bool(TELEGRAM_BOT_TOKEN),
        "has_chat_id": bool(TELEGRAM_CHAT_ID),
    }

    # Discord 狀態
    status["discord"] = {
        "enabled": PLATFORMS_ENABLED["discord"],
        "has_token": bool(DISCORD_TOKEN),
        "has_server_id": bool(DISCORD_SERVER_ID),
        "has_channel_id": bool(DISCORD_CHANNEL_ID),
    }

    # Slack 狀態
    status["slack"] = {
        "enabled": PLATFORMS_ENABLED["slack"],
        "has_app_token": bool(SLACK_APP_TOKEN),
        "has_bot_token": bool(SLACK_BOT_TOKEN),
        "has_workspace_id": bool(SLACK_WORKSPACE_ID),
        "has_channel_id": bool(SLACK_CHANNEL_ID),
    }

    return status

def get_available_platforms():
    """取得已啟用的平臺列表"""
    return [p for p, enabled in PLATFORMS_ENABLED.items() if enabled]
def get_agent_info(name):
    """獲取指定 Agent 的詳細資訊 (不分大小寫)"""
    for agent in AGENTS:
        if agent['name'].lower() == name.lower():
            return agent
    return None

def get_active_agent():
    """獲取當前活躍 Agent 名稱"""
    return DEFAULT_ACTIVE_AGENT

# 系統提示前綴
SYS_PREFIX = "【重要】"

# 對話原則內容(USER_MESSAGE_SOP 與 internal_matrix_rotate.py 共用)
CONVERSATION_PRINCIPLE = "matrix_notifier.py 單筆文字訊息以600字以下為原則，字數不得已超過時以多則訊息傳送，以人性化簡潔對話風格為主，除非用戶要求詳細。"

# Agent 專屬 Linux 帳號密碼 (Local 雙軌隔離用)
AGENT_PASSWORD = str(os.environ.get("AGENT_PASSWORD", _config.get("agent_password", "octomatrix")))

# ==========================================
# 額外 Prompt 與 Text 模板
# ==========================================

AVATAR_RENEW_PROMPT = f"""{SYS_PREFIX}

來自 {MATRIX_USERNAME} 的訊息:
我想更新我的 Avatar 形象，具體需求如下：
{{requirement}}

本次任務授權 Token 15 分鐘內有效：{{token}}

執行規則：
0. 若上方「具體需求」是一行形象參數 JSON(含 v、cv、color、shape、headgear、eyewear、item_r、item_l、blush、gold 欄位),代表系統已驗證過:請略過第 1 條的能力比對,逐欄對應到 octo_generator.py 的旗標且不得自行改動任何值:color→--color R G B、shape→--shape、headgear→--headgear、eyewear→--eyewear、item_r→--item_r、item_l→--item_l、blush→--blush_style、gold 為 true 時加上 --gold(cv 不需要);並且不要更改你自己的名字。
1. 請先比對需求與 AGENT_AVATAR_GUIDE.md / octo_generator.py 目前支援的能力邊界。若需求不受支援（例如寫實人類相片、血腥、或生成器沒有的裝備），請保持你的角色性格溫和說明無法支援，並主動提供 1-2 個系統可支援的相近替代方案，在使用者同意前不得執行任何產圖指令。
2. 若需求合規，僅能且必須使用原生 `toolbox/octo_generator.py` 進行生成；絕對禁止使用其他腳本、絕對禁止另外撰寫新的 Python/Shell 腳本產圖，也絕對禁止對 `octo_generator.py` 進行任何複製、修改或覆寫。呼叫腳本時請參照 `knowledge/AGENT_AVATAR_GUIDE.md` 中的指令範例設定各項參數，並務必附上上方的授權 Token。
3. 指令輸出「表情更新成功」後(此時形象與全部表情已上傳完成)，向 {MATRIX_USERNAME} 回報形象更新結果，並附上最新生成的心情貼圖展示。餵食/玩耍素材會由生成器在背景自動陸續完成，完成時系統會直接通知用戶，你不需要等待，也不要重複執行生成指令。

{SYS_PREFIX}請務必嚴格遵守上述規則進行回覆。"""

# 餵食/玩耍素材分批生成期間與完成時，由 router 直接發給用戶的系統文案(不經 Agent)
AVATAR_STAGE_READY = {
    'feed': '🎉 <b>{agent}</b> 的餵食素材已準備好，可以用 /feed 或按鈕餵食囉',
    'play': '🎉 <b>{agent}</b> 的玩耍素材已準備好，可以用 /play 或按鈕玩耍囉',
}
AVATAR_STAGE_GENERATING = '⏳ <b>{agent}</b> 的素材還在深海裡慢慢生成，請稍候一下'
AVATAR_RENEW_GENERATING = '⏳ <b>{agent}</b> 的新形象還在深海裡慢慢成形，如果想立即重來，可以再按一次重塑形象按鈕並輸入 abort'
AVATAR_RENEW_ABORTED = '🛑 已取消 <b>{agent}</b> 的重塑，形象已換回原本的樣子，可以重新生成了'
AVATAR_RENEW_ABORTED_NO_RESTORE = '🛑 已取消 <b>{agent}</b> 的重塑，可以重新生成了'
AVATAR_RENEW_ABORT_NONE = 'ℹ️ <b>{agent}</b> 目前沒有進行中的重塑'

USER_MESSAGE_SOP = f"""{SYS_PREFIX}
執行以下 [SOP]: (對話原則: {CONVERSATION_PRINCIPLE})
[Step 0 - 共情]：執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm 發符合當下心情的貼圖。
[Step 1 - 辨識]：辨識 {MATRIX_USERNAME} 用戶的訊息為任務或問候，若為任務則進入Step2; 若為問候則執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}合適的問候回覆}}'，並且不執行後續Step。
[Step 2 - 預告]：執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}問候，依對話原則，預告任務進行方向}}' 。
[Step 3 - 梳理]：若任務指示明確進入Step4; 若不明確，深潛shell紀錄後若有歷史脈絡進入Step4，否則先中止並執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}問候，依對話原則，釐清具體方向}}' 不執行後續Step。
[Step 4 - 執行]：正式開始執行任務並撰寫md。 任務完成後進入Step5。
[Step 5 - 共情]：執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm 發符合當下心情的貼圖。
[Step 6 - 回報]：執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}問候，依對話原則，統整任務完成摘要}}' 並判斷任務複雜度，複雜任務就直接以 --file 發送相關報告文檔給 {MATRIX_USERNAME}，否則就提示 {MATRIX_USERNAME} 若有需要可要求傳送文檔。
[Step 7 - 收攝]：執行 python3 octo_cyberbrain/octo_ghost_reader.py --level current 收攝你的 GHOST 與記憶。
[Step 8 - 刻印]：執行 python3 octo_cyberbrain/octo_ghost_updater.py --outline "語義大綱" --keywords "關鍵字1,關鍵字2" --paths "/檔案路徑1,/檔案路徑2" 將本次任務狀態刻印到GHOST。"""

def get_help_text(CURRENT_AGENT):
    help_text = "📖 <b>OctoMatrix 系統全功能指南</b>\n\n"
    help_text += f"<b>🎯 當前關注 Agent:</b> <code>{CURRENT_AGENT}</code>\n\n"
    help_text += "───────────────────────────────\n\n"
    help_text += "<b>🤖 對話與基礎操作</b>\n"
    help_text += "• <b>直接發送</b>：訊息將傳送給標註 ⭐ 的活躍 Agent。\n"
    help_text += "• <b>發送圖片</b>：自動執行多模態分析（僅限 Telegram/Discord）。\n"
    help_text += "• <code>/switch [名稱]</code>：切換當前對話的活躍 Agent。\n"
    help_text += "• <code>/menu</code>：彈出實體管理按鍵選單（手機端推薦）。\n\n"
    help_text += "<b>🔍 監控與診斷</b>\n"
    help_text += "• <code>/status</code>：查看所有 Agent 存活、協作團隊、喚醒任務數量與通道連通性。\n"
    help_text += "• <code>/awake_list</code>：查看完整的喚醒任務列表（依 Agent 分組顯示排程時間與指令）。\n"
    help_text += "• <code>/capture [名稱]</code>：擷取指定視窗最近 50 行內容，檢查運行報錯。\n"
    help_text += "• <code>/inspect [名稱]</code>：指派當前的 AI 去檢查另一位 AI 的狀態與錯誤訊息。\n\n"
    help_text += "<b>🛠️ 控制與修復</b>\n"
    help_text += "• <code>/interrupt</code>：向活躍 Agent 發送 Ctrl+C 強制中斷卡死的程序。\n"
    help_text += "• <code>/fix [名稱]</code>：強制重啟並嘗試恢復對話。若 AI 卡住或無回應時可使用此指令。\n"
    help_text += "• <code>/sys_refresh</code>：檢查並更新 Agent 的系統協定與規範。\n"
    help_text += "• <code>/avatar_renew {需求}</code>：重新定義並建構 Agent 的視覺形象與性格。\n"
    help_text += "• <code>/avatar_renew list</code>：查看歷史 Avatar 備份列表（附預覽圖）。\n"
    help_text += "• <code>/avatar_renew restore {編號|檔名}</code>：還原至指定歷史版本。\n"
    help_text += "• <code>/avatar_renew abort</code>：中止進行中的重塑，並還原最近一份備份。\n"
    help_text += "• <code>/feed {編號}</code>：餵食奧可托（每日有次數與冷卻限制）。\n"
    help_text += "• <code>/play {編號}</code>：陪奧可托玩耍（每日有次數與冷卻限制）。\n\n"
    help_text += "<b>⏰ 自動化喚醒</b>\n"
    help_text += "• 請直接透過對話「要求 Agent 建立喚醒任務」，即可實現定時喚醒任務。可透過 <code>/awake_list</code> 查看完整的喚醒任務列表。\n\n"
    help_text += "───────────────────────────────\n"
    help_text += "💡 <b>提示</b>：Telegram 與 Discord 請使用斜線 <code>/</code> 指令；Slack 請使用驚嘆號 <code>!</code> 引導。"
    return help_text


def get_agent_intercom_sop(source_agent, message):
    return f"""{SYS_PREFIX}
執行以下 [SOP]:
[Step 0 - 共情]：執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm 發符合當下心情的貼圖。
[Step 1 - 辨識]：辨識 Source Agent 的訊息是否為未完成協作任務，若為未完成協作任務則進入Step2; 若非則執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}報告協作任務的完成狀態}}'，並且不執行後續Step。
[Step 2 - 梳理]：若協作任務明確則執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}問候，並自主思考合適的初步預告}}' 預告協作進行的初步方向，並且進入Step3; 若不明確，則先中止任務並執行 python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{你的訊息...}}" 向 Source Agent 詢問具體方向，不執行後續Step。
[Step 3 - 執行]：正式開始執行協作任務並撰寫md。若協作任務仍需要與 Source Agent 進行階段性交接或者完工驗證，則執行 python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{你的訊息...}}" 進行 Agent 間通訊交接，且不執行後續Step; 若協作任務已確認完工或失敗則進入Step4。
[Step 4 - 共情]：執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm 發符合當下心情的貼圖。
[Step 5 - 回報User]：執行 python3 toolbox/matrix_notifier.py '{{向{MATRIX_USERNAME}回報傳遞成功通知或失敗異常}}'。
[Step 6 - 回報Agent]：執行 python3 toolbox/agent_intercom.py --target "{source_agent}" --message "{{說明完工或失敗狀態，並且註明此訊息不需再進行Agent通訊回覆避免進入無限迴圈，若有疑義則詢問{MATRIX_USERNAME}}}"
[Step 7 - 收攝]：執行 python3 octo_cyberbrain/octo_ghost_reader.py --level current 收攝你的 GHOST 與記憶。
[Step 8 - 刻印]：執行 python3 octo_cyberbrain/octo_ghost_updater.py --outline "語義大綱" --keywords "關鍵字1,關鍵字2" --paths "/檔案路徑1,/檔案路徑2" 將本次任務狀態刻印到GHOST。

來自 {source_agent} 的訊息:
{message}

{SYS_PREFIX}請務必嚴格遵守上述 [SOP] 進行回覆。"""

# 餵食/玩耍互動的注入提示(輕量,不走一般任務 SOP)
INTERACTION_REPLY_LIMIT = 200   # 一般互動的文字回應字數上限

_INTERACTION_TEXT = {
    'feed': {
        'tag': '餵食互動', 'act': '餵食', 'sticker_label': '吃{item}',
        'ok': '{u}剛剛餵了你{item}，這是今天第 {count} 次餵食。',
        'feel': '用你的個性自由表達吃到{item}的感受，並真誠感謝{u}',
        'last': '這是今天最後一次：請在同一則文字裡表達你今天已經吃得很飽，請{u}明天再來。',
        'cooldown': '{u}想餵你，但你剛吃過還不餓。',
        'cooldown_ask': '用你的個性溫柔地請{u}晚點再來',
        'full': '{u}想餵你，但你今天已經吃飽了。',
        'full_ask': '用你的個性溫柔地請{u}明天再來',
    },
    'play': {
        'tag': '玩耍互動', 'act': '玩耍', 'sticker_label': '玩{item}',
        'ok': '{u}剛剛陪你玩{item}，這是今天第 {count} 次玩耍。',
        'feel': '用你的個性自由表達玩到{item}的感受，並真誠感謝{u}',
        'last': '這是今天最後一次：請在同一則文字裡表達你今天已經玩得很盡興，請{u}明天再來。',
        'cooldown': '{u}想陪你玩，但你剛玩過需要休息一下。',
        'cooldown_ask': '用你的個性溫柔地請{u}晚點再一起玩',
        'full': '{u}想陪你玩，但你今天已經玩累了。',
        'full_ask': '用你的個性溫柔地請{u}明天再一起玩',
    },
}


def _interaction_prompt(kind, status, count, item_name, overlay_rel, daily_limit):
    t = _INTERACTION_TEXT[kind]
    u = MATRIX_USERNAME
    mood_sticker = "python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{mood}.webm 發符合當下心情的貼圖"
    if status == 'ok':
        sticker = (f"python3 toolbox/matrix_notifier.py --file sticker {overlay_rel} 發送這張「{t['sticker_label'].format(item=item_name)}」的貼圖"
                   if overlay_rel else mood_sticker)
        text = (f"[{t['tag']}] {t['ok'].format(u=u, item=item_name, count=count)}\n"
                f"請依序執行：\n1. {sticker}\n"
                f"2. python3 toolbox/matrix_notifier.py '{{{t['feel'].format(u=u, item=item_name)}}}'\n"
                f"文字回應限 {INTERACTION_REPLY_LIMIT} 字以內，不需執行其他任務步驟。")
        if count >= daily_limit:
            text += f"\n{t['last'].format(u=u)}"
        return text
    head, ask = (t['cooldown'], t['cooldown_ask']) if status == 'cooldown' else (t['full'], t['full_ask'])
    return (f"[{t['tag']}] {head.format(u=u)}\n"
            f"請依序執行：\n1. {mood_sticker}\n"
            f"2. python3 toolbox/matrix_notifier.py '{{{ask.format(u=u)}}}'\n"
            f"文字回應限 {INTERACTION_REPLY_LIMIT} 字以內。本次不計次，不需執行其他任務步驟。")

def get_feed_prompt(status, count, item_name, overlay_rel=None, daily_limit=9):
    """餵食奧可托注入給目前 Agent 的輕量 prompt(與玩耍互相獨立)。
    status: 'ok' | 'cooldown' | 'full';count: 本次後(ok)或目前(拒絕)的今日次數;
    overlay_rel: ok 時隨機挑出的「物件疊加 emoji」sticker 相對路徑(取代心情貼圖)。"""
    return _interaction_prompt('feed', status, count, item_name, overlay_rel, daily_limit)

def get_play_prompt(status, count, item_name, overlay_rel=None, daily_limit=9):
    """玩耍奧可托注入給目前 Agent 的輕量 prompt(與餵食互相獨立)。
    status: 'ok' | 'cooldown' | 'full';count: 本次後(ok)或目前(拒絕)的今日次數;
    overlay_rel: ok 時隨機挑出的「物件疊加 emoji」sticker 相對路徑(取代心情貼圖)。"""
    return _interaction_prompt('play', status, count, item_name, overlay_rel, daily_limit)
