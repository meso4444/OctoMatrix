#!/usr/bin/env python3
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

# -*- coding: utf-8 -*-
"""
🔄 OctoMatrix Router (octo_router.py) - 終極穩定功能對標版 (修復 Loop 遞迴)
"""

import html
import os
import sys
import json
import threading
import logging
from logging.handlers import RotatingFileHandler
import subprocess
import time
import requests
import uuid
import re
import secrets
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, asdict

from flask import Flask, request, jsonify
from config import (
    SYS_PREFIX,
    TELEGRAM_GATEWAY_PORT,
    AGENTS, DEFAULT_ACTIVE_AGENT, TMUX_SESSION_NAME, CUSTOM_MENU,
    COLLABORATION_GROUPS, get_agent_info, AWAKE_YAML_PATH, MATRIX_USERNAME
)
from tools.notification.matrix_notifier import MatrixNotifier, reply_ctx
from awake_manager import AwakeManager

# log 集中放在專案根目錄的 logs/(服務啟動時自動建立)；建立失敗才退回 /tmp
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
try:
    os.makedirs(LOG_DIR, mode=0o750, exist_ok=True)
except OSError:
    LOG_DIR = '/tmp'

logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] %(message)s',
    handlers=[
        RotatingFileHandler(os.path.join(LOG_DIR, 'octo_router.log'), maxBytes=2*1024*1024, backupCount=3, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

ROUTER_PORT = int(os.getenv('ROUTER_PORT', 12210))
# 預設僅本機(127.0.0.1)，Docker 容器化部署才需要對外(0.0.0.0)，由部署層透過環境變數覆寫
ROUTER_HOST = os.getenv('ROUTER_HOST', '127.0.0.1')
script_dir = os.path.dirname(os.path.abspath(__file__))
AGENT_HOME_BASE = os.path.join(script_dir, 'agent_home')

# 暫存的 Avatar 更新 Token，格式： { agent_name: {"token": "...", "expires_at": datetime} }
avatar_tokens = {}

# 餵食/玩耍素材分階段上傳的「續傳憑證」：階段一(base + 表情)以 Token 上傳成功後發放，背景程序憑它分批上傳
# food/、toy/ 底下的 webm；權限比 Token 窄，每批成功滾動延長效期，最後一批(final)或超限即失效。
# 格式： { agent_name: {"ticket": "...", "expires_at": datetime, "max_expires_at": datetime, "batches": int, "notified": set} }
avatar_stage_tickets = {}
avatar_stage_lock = threading.Lock()
STAGE_TICKET_ROLLING = timedelta(minutes=10)    # 每批成功後，效期延長為「現在 + 10 分鐘」
STAGE_TICKET_MAX_AGE = timedelta(minutes=60)    # 絕對上限
STAGE_MAX_BATCHES = 40                          # 一輪預期 16 批(餵食 8 + 玩耍 8)，留重試餘裕
STAGE_MAX_BATCH_FILES = 8                       # 一批預期 4 檔
STAGE_MAX_FILE_BYTES = 2 * 1024 * 1024
STAGE_MAX_BATCH_BYTES = 8 * 1024 * 1024
STAGE_FILE_RE = re.compile(r'^(food|toy)/[A-Za-z0-9_\-]+\.webm$')
AVATAR_ABORT_FLAG = '.avatar_abort'             # 中止重塑旗標(置於 agent_home 下)，背景生成程序偵測到即自行終止並刪除旗標


def _issue_stage_ticket(agent_name):
    now = datetime.now()
    ticket = secrets.token_urlsafe(24)
    # 上一輪被 abort 時 router 寫下的中止旗標:生成器以 Agent 帳號執行,在 sticky 的 agent_home 刪不掉 router 帳號擁有的檔案,
    # 旗標殘留會讓新一輪的階段二一啟動就被看門狗殺掉。只有旗標擁有者(router)刪得掉,所以在發新憑證(階段二開始前)清掉。
    try:
        os.remove(os.path.join(AGENT_HOME_BASE, agent_name, AVATAR_ABORT_FLAG))
    except OSError:
        pass
    with avatar_stage_lock:
        avatar_stage_tickets[agent_name] = {
            "ticket": ticket, "expires_at": now + STAGE_TICKET_ROLLING, "max_expires_at": now + STAGE_TICKET_MAX_AGE,
            "batches": 0, "notified": set(),
        }
    return ticket


def _stage_generating(agent_name):
    """該 Agent 是否有有效的續傳憑證(素材正在背景生成中)。"""
    with avatar_stage_lock:
        st = avatar_stage_tickets.get(agent_name)
        return bool(st) and datetime.now() <= st["expires_at"] and datetime.now() <= st["max_expires_at"]

# 固化端口訊息
try:
    with open(os.path.join(script_dir, '.router_port'), 'w') as f:
        f.write(str(ROUTER_PORT))
except: pass

@dataclass
class MCMessage:
    source: str
    user_id: str
    username: str
    content: str
    timestamp: str = None
    metadata: Dict[str, Any] = None

    def __post_init__(self):
        if self.timestamp is None: self.timestamp = datetime.now().isoformat()
        if self.metadata is None: self.metadata = {}

USER_STATES = {}
CURRENT_AGENT = DEFAULT_ACTIVE_AGENT
COMMAND_COOLDOWNS = {}

def check_cooldown(agent_name: str, cmd_type: str, cooldown_sec: int = 10) -> bool:
    global COMMAND_COOLDOWNS
    now = time.time()
    key = f"{agent_name}_{cmd_type}"
    if key in COMMAND_COOLDOWNS and now - COMMAND_COOLDOWNS[key] < cooldown_sec:
        return False
    COMMAND_COOLDOWNS[key] = now
    return True

class AtomicInjector:
    def __init__(self, session_name: str):
        self.session_name = session_name
        self.lock = threading.Lock()
        self.last_inject_time = 0.0

    def check_session(self, window_name: str) -> bool:
        try:
            result = subprocess.run(['tmux', 'has-session', '-t', f'{self.session_name}:{window_name}'], capture_output=True)
            return result.returncode == 0
        except: return False

    def send_interrupt(self, agent_name: str) -> bool:
        target = f"{self.session_name}:{agent_name}"
        target_info = get_agent_info(agent_name)
        engine = target_info.get('engine', '').lower() if target_info else 'gemini'
        
        if engine == 'pi':
            # Pi 不需要忙碌判斷，Ctrl-C 不適用，中斷操作直接送 Escape
            subprocess.run(['tmux', 'send-keys', '-t', target, "Escape"], check=False)
            time.sleep(0.5)
            return True
        elif engine == 'codex':
            try:
                res = subprocess.run(['tmux', 'capture-pane', '-p', '-t', target], capture_output=True, text=True)
                lines = [line for line in res.stdout.split('\n') if line.strip()]
                if 'Working (' in '\n'.join(lines[-20:]):
                    subprocess.run(['tmux', 'send-keys', '-t', target, "C-c"], check=False)
                    time.sleep(0.5)
                    subprocess.run(['tmux', 'send-keys', '-t', target, "Escape"], check=False)
                    time.sleep(0.5)
                    return True
                return False
            except Exception as e:
                logger.error(f"❌ [Injector] capture-pane failed: {e}")
                return False
        else:
            subprocess.run(['tmux', 'send-keys', '-t', target, "C-c"], check=False)
            time.sleep(0.5)
            subprocess.run(['tmux', 'send-keys', '-t', target, "Escape"], check=False)
            time.sleep(0.5)
            return True

    def inject(self, content: str, agent_name: str, interrupt_first: bool = False) -> bool:
        with self.lock:
            try:
                now = time.time()
                elapsed = now - self.last_inject_time
                if elapsed < 3.0:
                    time.sleep(3.0 - elapsed)

                if not self.check_session(agent_name): 
                    logger.error(f"❌ [Injector] 找不到 Tmux 視窗: {agent_name}")
                    return False
                target = f"{self.session_name}:{agent_name}"
                
                if interrupt_first:
                    # 🚀 Codex 狀態感知中斷，其他引擎無條件中斷
                    self.send_interrupt(agent_name)

                escaped = content.replace('!', '！').replace('$', '\\$')
                
                # 🚀 物理注入硬化：文字與 Enter 物理分離
                subprocess.run(['tmux', 'send-keys', '-t', target, '\x1b[200~'])
                subprocess.run(['tmux', 'send-keys', '-t', target, '-l', '--', escaped], check=True)
                subprocess.run(['tmux', 'send-keys', '-t', target, '\x1b[201~'])
                time.sleep(1.2)
                subprocess.run(['tmux', 'send-keys', '-t', target, 'Enter'], check=True)
                
                # 🚀 強制執行雙重 Enter 協議
                time.sleep(1.2)
                subprocess.run(['tmux', 'send-keys', '-t', target, 'Enter'], check=True)
                self.last_inject_time = time.time()
                return True
            except Exception as e:
                logger.error(f"❌ [Injector] 物理注入失敗: {e}")
                return False


class CommandHandler:
    def __init__(self, injector: AtomicInjector, notifier: MatrixNotifier, awake=None):
        self.injector = injector
        self.notifier = notifier
        self.awake = awake

    def handle(self, msg: MCMessage) -> bool:
        global CURRENT_AGENT, USER_STATES
        if not msg.content: return False
        content = msg.content.strip()
        timestamp = datetime.now().strftime('%H:%M:%S')
        target_agent = msg.metadata.get('target_agent', CURRENT_AGENT)
        reply_ctx.agent = target_agent      # Octo App：router 自己組的回覆放進同一個聊天室

        # 1. 處理等待輸入狀態 (非遞迴)
        if msg.user_id in USER_STATES:
            state = USER_STATES[msg.user_id]
            content = state['command_template'].replace('{input}', content)
            del USER_STATES[msg.user_id]

        # 2. 處理選單標籤轉譯 (非遞迴)
        for row in CUSTOM_MENU:
            for item in row:
                label = item.get('label') if isinstance(item, dict) else item
                if content == label:
                    command = item.get('command', '')
                    if '{input}' in command:
                        USER_STATES[msg.user_id] = {'command_template': command}
                        self.notifier.notify(msg.source, 'custom', {'content': item.get('prompt', '請輸入內容:')})
                        return True
                    content = command # 物理替換內容，向下執行，不觸發遞迴

        cmd_content = content.lower().strip()

        def is_cmd(c, name): return c == name or c.startswith(name + ' ')
        
        # 記錄用戶最後所在的通道(.last_source):用戶本人從通道傳來的任何輸入(一般訊息、指令、語音、檔案、按鈕)都算,
        # 這樣之後 Agent 的回覆與背景通知才會跟著用戶走;必須放在指令分支之前,否則 /feed、/play 這類指令會 return 而沒更新。
        # 系統來源(awake、reaper、system_flush)不在名單內,不會寫入。
        if msg.source in ['telegram', 'discord', 'slack', 'octo_app']:
            source_file = os.path.join(script_dir, '.last_source')
            try:
                source_data = {'platform': msg.source, 'user_id': msg.user_id, 'username': msg.username, 'timestamp': datetime.now().isoformat()}
                with open(source_file, 'w') as f: json.dump(source_data, f)
            except: pass

        # 3. 核心指令處理分支
        interfering_cmds = ['/interrupt', '/sys_refresh']
        is_interfering = cmd_content in interfering_cmds or is_cmd(cmd_content, '/inspect') or is_cmd(cmd_content, '/fix') or is_cmd(cmd_content, '/avatar_renew')

        if is_interfering:
            flag_file = os.path.join(AGENT_HOME_BASE, target_agent, 'octo_cyberbrain', '.rotation_flag')
            if os.path.exists(flag_file) and msg.source not in ['reaper', 'system_flush']:
                self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> 系統正在進行 GHOST 深度重整，請待重置完畢後再執行視窗干涉指令。'})
                return True

        if is_cmd(cmd_content, '/switch'):
            parts = content.split()
            if len(parts) > 1:
                target = parts[1].lower()
                found = next((a for a in AGENTS if a['name'].lower() == target), None)
                if found:
                    CURRENT_AGENT = found['name']
                    self.notifier.notify(msg.source, 'custom', {'content': f'🫧 <code>{CURRENT_AGENT}</code> 等待著你的呼喚'})
            return True
        elif cmd_content == '/status':
            self._send_status(msg); return True
        elif cmd_content == '/awake_list':
            self._send_awake_list(msg); return True
        elif cmd_content == '/help':
            self._send_help(msg); return True
        elif cmd_content == '/menu':
            self._send_menu(msg); return True
        elif cmd_content == '/interrupt':
            if not check_cooldown(target_agent, 'interrupt'):
                self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> 操作冷卻中，請稍後再試。'})
                return True
            target_info = get_agent_info(target_agent)
            engine = target_info.get('engine', '').lower() if target_info else 'gemini'
            if engine == 'pi':
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "Escape"], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🛑 已發送中斷訊號至 <b>[{target_agent}]</b>'})
            elif engine == 'codex':
                target = f'{TMUX_SESSION_NAME}:{target_agent}'
                res = subprocess.run(['tmux', 'capture-pane', '-p', '-t', target], capture_output=True, text=True)
                lines = [line for line in res.stdout.split('\n') if line.strip()]
                if 'Working (' in '\n'.join(lines[-20:]):
                    subprocess.run(['tmux', 'send-keys', '-t', target, "C-c"], check=False)
                    time.sleep(0.5)
                    subprocess.run(['tmux', 'send-keys', '-t', target, "Escape"], check=False)
                    self.notifier.notify(msg.source, 'custom', {'content': f'🛑 已發送中斷訊號至 <b>[{target_agent}]</b>'})
                else:
                    self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>[{target_agent}]</b> 處於空閒狀態，略過中斷。'})
            else:
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "C-c"], check=False)
                time.sleep(0.5)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "Escape"], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🛑 已發送中斷訊號至 <b>[{target_agent}]</b>'})
            return True
        elif is_cmd(cmd_content, '/sys_refresh'):
            parts = cmd_content.split(' ', 1)
            refresh_target = parts[1].strip() if len(parts) > 1 else target_agent
            agents_to_refresh = [a['name'] for a in AGENTS] if refresh_target == 'all' else [refresh_target]
            
            for t_agent in agents_to_refresh:
                if not check_cooldown(t_agent, 'sys_refresh'):
                    self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{t_agent}]</b> 操作冷卻中，請稍後再試。'})
                    continue
                target_info = get_agent_info(t_agent)
                engine = target_info.get('engine', '').lower() if target_info else 'gemini'
                usecase = target_info.get('usecase', '無描述') if target_info else '無描述'
                if engine == "claude":
                    engine_doc_name = "CLAUDE.md"
                elif engine == "codex" or engine == "pi":
                    engine_doc_name = "AGENTS.md"
                elif engine == "agy":
                    engine_doc_name = "GEMINI.md"
                else:
                    engine_doc_name = "GEMINI.md"
    
                home_path = os.path.join(AGENT_HOME_BASE, t_agent)
                rules_path = os.path.join(home_path, 'agent_home_rules.md')
                protocol_path = os.path.join(home_path, 'AGENT_PROTOCOL.md')
    
                collab_context_lines = []
                for grp in COLLABORATION_GROUPS:
                    if t_agent in grp.get('members', []):
                        collab_context_lines.append(f"- 所屬團隊: {grp.get('name')} ({grp.get('description', '')})")
                        collab_context_lines.append("  團隊成員權責:")
                        roles = grp.get('roles', {})
                        for member, role in roles.items():
                            marker = " (你)" if member == t_agent else ""
                            collab_context_lines.append(f"  * {member}{marker}: {role}")
                        collab_context_lines.append("")
                collab_context = "\n".join(collab_context_lines) if collab_context_lines else "無特定協作團隊配置。"
    
                template_path = os.path.join(script_dir, 'agent_rule_gen_template.txt')
                try:
                    with open(template_path, 'r', encoding='utf-8') as f:
                        gen_template = f.read()
                    # /sys_refresh 只是重建既有 Agent 的規範文件，不是首次建立，不該每次都
                    # 重新觸發 Avatar 生成任務；此段落只在 setup_agent_env.py 的首次建立
                    # 流程才需要完整保留 (Kenzan 2026-08-30 要求排除)。
                    avatar_marker = "=== 視覺形象建構任務 ==="
                    if avatar_marker in gen_template:
                        gen_template = gen_template.split(avatar_marker, 1)[0].rstrip() + "\n"
                    check_prompt = f"{SYS_PREFIX}\n" + (gen_template.replace('{agent_name}', t_agent)
                                         .replace('{agent_usecase}', usecase)
                                         .replace('{engine_doc_name}', engine_doc_name)
                                         .replace('{rules_path}', rules_path)
                                         .replace('{protocol_path}', protocol_path)
                                         .replace('{collaboration_context}', collab_context)
                                         .replace('{home_path}', home_path))
                except Exception as e:
                    logger.error(f"❌ [Router] 無法讀取規範模板: {e}")
                    self.notifier.notify(msg.source, 'custom', {'content': f'❌ <b>[{t_agent}]</b> 規範重建失敗：無法讀取模板 ({e})'})
                    continue
    
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '\x1b[200~'])
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '-l', '--', check_prompt], check=False)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '\x1b[201~'])
                time.sleep(0.5)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', 'Enter'], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🔄 已向 <b>[{t_agent}]</b> 發送完整規範重建指令'})
            return True
        elif is_cmd(cmd_content, '/avatar_renew'):
            parts = content.split(' ', 1)
            requirement = parts[1].strip() if len(parts) > 1 else "無特定需求"
            req_lower = requirement.lower()
            import config
            if req_lower == 'abort':  # 中止不受冷卻與「生成中」限制
                self._abort_avatar_renew(msg, target_agent)
                return True
            from_website = (msg.source == 'website')     # 官網代為注入:被擋時不打擾用戶,結果由 /inject 的回應告訴官網
            if not check_cooldown(target_agent, 'avatar_renew'):
                reply_ctx.inject_result = 'cooldown'
                if not from_website:
                    self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> 操作冷卻中，請稍後再試。'})
                return True

            # [指令攔截] 檢查是否為歷史管理指令
            if req_lower != 'list' and _stage_generating(target_agent):
                reply_ctx.inject_result = 'generating'
                if not from_website:
                    self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_RENEW_GENERATING.format(agent=target_agent)})
                return True
            if req_lower == 'list':
                self._list_avatar_backups(msg, target_agent)
                return True
            elif req_lower.startswith('restore'):
                restore_parts = requirement.split(None, 1)
                restore_target = restore_parts[1].strip() if len(restore_parts) > 1 else ""
                self._restore_avatar_backup(msg, target_agent, restore_target)
                return True
                
            if self._reject_if_blocked(msg, target_agent):
                reply_ctx.inject_result = 'blocked'
                return True
            # 產生 15 分鐘後過期的 Token(生成慢的機器全套約 7-9 分鐘,上傳時才驗證)
            token = str(uuid.uuid4())
            avatar_tokens[target_agent] = {
                "token": token,
                "expires_at": datetime.now() + timedelta(minutes=15)
            }
            
            import config
            prompt = config.AVATAR_RENEW_PROMPT.format(token=token, requirement=requirement)

            subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', '\x1b[200~'])
            subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', '-l', '--', prompt], check=False)
            subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', '\x1b[201~'])
            time.sleep(0.5)
            subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', 'Enter'], check=False)
            reply_ctx.inject_result = 'accepted'
            if not from_website:
                self.notifier.notify(msg.source, 'custom', {'content': f'🎨 已指派 <b>[{target_agent}]</b> 進行 Avatar 更新任務...'})
            return True
        elif is_cmd(cmd_content, '/feed'):
            return self._handle_feed(msg, target_agent, content)
        elif is_cmd(cmd_content, '/play'):
            return self._handle_play(msg, target_agent, content)
        elif is_cmd(cmd_content, '/inspect'):
            parts = content.split()
            if len(parts) > 1:
                target = parts[1]
                res = subprocess.run(['tmux', 'capture-pane', '-t', f'{TMUX_SESSION_NAME}:{target}', '-p'], capture_output=True, text=True)
                output = "\n".join(res.stdout.split('\n')[-50:])
                import config
                prompt = f"""{config.USER_MESSAGE_SOP}

來自 {MATRIX_USERNAME} 的訊息:
以下是目前 {target} 的狀態，請分析...
{output}

{SYS_PREFIX}請務必嚴格遵守上述 [SOP] 進行回覆。"""
                self.injector.inject(prompt, target_agent)
                _reply_watch_on_inject(target_agent, msg.source)
                self.notifier.notify(msg.source, 'custom', {'content': f'🔍 已指派 {target_agent} 檢查 {target}...'})
            return True
        elif is_cmd(cmd_content, '/fix'):
            parts = content.split()
            if len(parts) > 1:
                target_name = parts[1]
                target_info = get_agent_info(target_name)
                if target_info:
                    engine = target_info.get('engine', '').lower()
                    self.notifier.notify(msg.source, 'custom', {'content': f'🚑 系統啟動 <b>[{target_name}]</b> 的硬重置修復 (引擎: {engine})...'})
                    try:
                        # 建立 .fix_flag 標記檔以啟動 pending 緩衝阻斷
                        agent_dir = os.path.join(AGENT_HOME_BASE, target_name)
                        fix_flag = os.path.join(agent_dir, 'octo_cyberbrain', '.fix_flag')
                        try:
                            os.makedirs(os.path.dirname(fix_flag), exist_ok=True)
                            open(fix_flag, 'w').close()
                        except: pass

                        subprocess.run(['tmux', 'kill-window', '-t', f'{TMUX_SESSION_NAME}:{target_name}'], check=False)
                        time.sleep(1)
                        subprocess.Popen(['python3', os.path.join(script_dir, 'setup_agent_env.py'), '--agent', target_name])
                        self.notifier.notify(msg.source, 'custom', {'content': f'✅ <b>[{target_name}]</b> 重啟程序已執行，請等待 Agent 恢復連線。'})
                    except Exception as e:
                        self.notifier.notify(msg.source, 'custom', {'content': f'❌ 修復 {target_name} 失敗: {e}'})
                else:
                    self.notifier.notify(msg.source, 'custom', {'content': f'❌ 找不到配置檔中的 Agent: {target_name}'})
            return True
        elif is_cmd(cmd_content, '/capture'):
            parts = content.split()
            if len(parts) > 1:
                cap_target = parts[1]
                res = subprocess.run(['tmux', 'capture-pane', '-t', f'{TMUX_SESSION_NAME}:{cap_target}', '-p'], capture_output=True, text=True)
                output = "\n".join(res.stdout.split('\n')[-50:])
                self.notifier.notify(msg.source, 'custom', {'content': f"📸 <b>[{cap_target}]</b> 畫面擷取:\n<code>{output}</code>"})
            return True


        # 🎙️ 語音訊息自動解析:若該 Agent 已安裝 octo-speech-recognizer skill,router 直接執行辨識,
        # 把指令全文與 JSON 全文併入 content,一併走下方一般對話 SOP(不再要求 Agent 自己判斷要不要呼叫)。
        # 未安裝則不做任何事,維持 gateway 組好的一般檔案提示,交由 Agent 自行處理(2026-11-04 Kenzan 裁示)。
        voice_acked = False
        # GHOST 重置/修復中(.rotation_flag/.fix_flag)照常辨識,但不先回「聽見呼喚」,辨識結果隨下方 pending 路線暫存並回等待回音(與一般檔案相同)
        voice_ghost_busy = any(os.path.exists(os.path.join(AGENT_HOME_BASE, target_agent, 'octo_cyberbrain', f)) for f in ('.rotation_flag', '.fix_flag'))
        if msg.source in ('telegram', 'octo_app') and msg.metadata.get('file_type') == 'voice':
            voice_local_path = msg.metadata.get('local_path')
            speech_skill_path = os.path.join(AGENT_HOME_BASE, target_agent, 'skillbox', 'octo-speech-recognizer', 'octo_speech_recognizer.py')
            if voice_local_path and os.path.exists(speech_skill_path):
                speech_cmd = ['python3', speech_skill_path, voice_local_path, '--format', 'json']
                # 辨識要等數秒,先回「聽見呼喚」與 base 貼圖,避免使用者以為沒收到
                if not voice_ghost_busy:
                    self._send_connected_ack(msg, target_agent, timestamp)
                    voice_acked = True
                try:
                    speech_res = subprocess.run(speech_cmd, capture_output=True, text=True, timeout=30)
                    speech_output = (speech_res.stdout or speech_res.stderr).strip() or f'(無輸出,exit code {speech_res.returncode})'
                    # 辨識成功:gateway 的檔案提示(含路徑)已在指令全文中,不重複帶入,只保留使用者說明(caption)
                    voice_caption = content.split('\n\n', 1)[1] if '\n\n' in content else ''
                    content = (f"{voice_caption}\n\n" if voice_caption else "") + (
                               f"系統已自動執行以下指令解析這則語音:\n{' '.join(speech_cmd)}\n\n"
                               f"指令輸出(JSON):\n{speech_output}\n\n"
                               f"請依上述結果處理使用者的語音內容;若結果顯示 has_speech 為 false、有錯誤,或你覺得內容不合理,"
                               f"可以自己重新執行上方指令路徑(可換參數,如 --no-tone)再次確認。")
                except subprocess.TimeoutExpired:
                    # 逾時:退回一般收檔提示,但額外提示 Agent 自己呼叫 skill(不是單純的一般收檔路線)
                    content = (f"{content}\n\n"
                               f"系統嘗試自動解析這則語音但逾時 30 秒,未取得結果。"
                               f"請你自己執行以下指令進行語音辨識,再依結果處理使用者的內容:\n{' '.join(speech_cmd)}")
                except Exception as e:
                    content = (f"{content}\n\n"
                               f"系統嘗試自動解析這則語音時發生錯誤({e})。"
                               f"請你自己執行以下指令進行語音辨識,再依結果處理使用者的內容:\n{' '.join(speech_cmd)}")

        # ==========================================
        # 🛡️ 注入標準化 SOP (Matrix 訊息處理流程)
        # ==========================================
        if msg.source in ['telegram', 'discord', 'slack', 'octo_app', 'awake'] and '執行以下 [SOP]:' not in content:
            import config
            is_direct_chat = msg.source in ['telegram', 'discord', 'slack', 'octo_app']  # Awake 排程排除在 Harness Cooldown 範圍外
            if is_direct_chat and config.HARNESS_COOLDOWN_SEC > 0 and not check_cooldown(target_agent, 'harness_cooldown_user', config.HARNESS_COOLDOWN_SEC):
                final_message = f"\n來自 {MATRIX_USERNAME} 的訊息:\n{content}"
            else:
                sop = f"""{config.USER_MESSAGE_SOP}

來自 {MATRIX_USERNAME} 的訊息:
{content}

{SYS_PREFIX}請務必嚴格遵守上述 [SOP] 進行回覆。"""
                final_message = sop
        else:
            final_message = content

        # 👻 GHOST 實體檔案阻塞與積累機制
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        flag_file = os.path.join(agent_dir, 'octo_cyberbrain', '.rotation_flag')
        fix_flag = os.path.join(agent_dir, 'octo_cyberbrain', '.fix_flag')
        pending_user_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_user.txt')

        if msg.source not in ['reaper', 'system_flush'] and (os.path.exists(flag_file) or os.path.exists(fix_flag)):
            try:
                with open(pending_user_file, 'a', encoding='utf-8') as f:
                    if os.path.exists(pending_user_file) and os.path.getsize(pending_user_file) > 0:
                        f.write("\n\n")
                    f.write(content) # 只存純淨的用戶訊息
                if msg.source not in ['awake', 'reaper_idle']:
                    self.notifier.notify(msg.source, 'custom', {'content': f'🐚 <b>{target_agent}</b> 正在喚醒深海回音，靜靜聆聽……'})
                    sleepy_webm = os.path.join(agent_dir, 'avatar/emojis/sleepy.webm')
                    sleepy_png = os.path.join(agent_dir, 'avatar/emojis/sleepy.png')
                    sleepy_path = sleepy_webm if os.path.exists(sleepy_webm) else sleepy_png
                    if os.path.exists(sleepy_path):
                        self.notifier.notify_file(msg.source, sleepy_path, file_type='sticker')
                return True
            except Exception as e:
                logger.error(f"❌ [Router] 寫入暫存檔失敗: {e}")

        success = self.injector.inject(final_message, target_agent, interrupt_first=(msg.source not in ['awake', 'reaper_idle', 'system_flush']))
        if success:
            _reply_watch_on_inject(target_agent, msg.source)
        if success and not voice_acked and msg.source not in ['awake', 'reaper_idle']:
            self._send_connected_ack(msg, target_agent, timestamp)

        return success

    def _send_connected_ack(self, msg, target_agent, timestamp):
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        if msg.source != 'octo_app':       # Octo App 通道不需要再傳「聽見了你的呼喚」文字,保留下方的頭像貼圖
            self.notifier.notify(msg.source, 'matrix_connected', {'timestamp': timestamp, 'agent_name': target_agent})
        
        # 自動發送 Agent Avatar 貼圖
        avatar_dir = os.path.join(agent_dir, 'avatar')
        base_webm = os.path.join(avatar_dir, 'base.webm')
        base_png = os.path.join(avatar_dir, 'base.png')
        sticker_path = None
        if os.path.exists(base_webm):
            sticker_path = base_webm
        elif os.path.exists(base_png):
            sticker_path = base_png
        else:
            import glob
            webm_files = glob.glob(os.path.join(avatar_dir, '*.webm'))
            if webm_files:
                sticker_path = webm_files[0]
            else:
                png_files = glob.glob(os.path.join(avatar_dir, '*.png'))
                if png_files:
                    sticker_path = png_files[0]
        
        if sticker_path:
            self.notifier.notify_file(msg.source, sticker_path, file_type='sticker')

    def _send_status(self, msg: MCMessage):
        # Octo AI Agents：只放存活狀態/簡介/是否活躍，協作團隊資訊改到下面獨立區塊，不再混在同一行
        agent_status_list = []
        for a in AGENTS:
            name = a['name']
            status = "🟢" if self.injector.check_session(name) else "🔴"
            active = " (⭐ 活躍)" if name == CURRENT_AGENT else ""
            agent_status_list.append(f"{status} <b>[{name}]</b> {a.get('description', '')}{active}")

        # 👥 協作團隊：獨立區塊，依團隊分組列出成員與權責，跟上面的 Agent 簡介分離
        team_sections = []
        for grp in COLLABORATION_GROUPS:
            roles = grp.get('roles', {})
            if not roles: continue
            member_lines = [f"  • {member}: {role}" for member, role in roles.items()]
            team_sections.append(f"<b>[{grp.get('name')}]</b> {grp.get('description', '')}\n" + "\n".join(member_lines))
        team_block = "\n\n👥 <b>協作團隊:</b>\n" + "\n\n".join(team_sections) if team_sections else ""

        # ⏰ 喚醒任務：status 這裡只留一行數量指標，完整列表改由獨立按鈕/指令 /awake_list 顯示
        awake_count = len(self.awake.list_jobs().get('jobs', [])) if self.awake else 0
        awake_line = f"⏰ <b>喚醒任務:</b> {awake_count} 個進行中（詳情請按『⏰ 喚醒任務』或輸入 /awake_list）"

        channels_status = []
        try:
            tg_stat = "🟢" if subprocess.run(['curl', '-s', f'http://localhost:{TELEGRAM_GATEWAY_PORT}/health'], timeout=2).returncode == 0 else "🔴"
        except: tg_stat = "🔴"
        channels_status.append(f"• Telegram: {tg_stat}")
        channels_status.append(f"• Discord: {'🟢' if subprocess.run(['pgrep', '-f', 'discord_gateway.py']).returncode == 0 else '🔴'}")
        channels_status.append(f"• Slack: {'🟢' if subprocess.run(['pgrep', '-f', 'slack_socket_gateway.py']).returncode == 0 else '🔴'}")

        status_text = "📊 <b>OctoMatrix 狀態報告</b>\n\n" + \
                      "🤖 <b>Octo AI Agents:</b>\n" + "\n".join(agent_status_list) + \
                      team_block + "\n\n" + \
                      awake_line + "\n\n" + \
                      "🌐 <b>通道狀態:</b>\n" + "\n".join(channels_status)
        self.notifier.notify(msg.source, 'custom', {'content': status_text})

    def _send_awake_list(self, msg: MCMessage):
        if not self.awake:
            self.notifier.notify(msg.source, 'custom', {'content': '⏰ <b>喚醒任務</b>\n\n喚醒系統未啟用。'})
            return

        jobs = self.awake.list_jobs().get('jobs', [])
        if not jobs:
            self.notifier.notify(msg.source, 'custom', {'content': '⏰ <b>喚醒任務 (0)</b>\n\n目前沒有進行中的喚醒任務。'})
            return

        # 依 target_agent 分組(版本B)：同一個 Agent 底下的任務集中顯示，任務多時比逐筆平鋪好掃描
        grouped = {}
        for j in jobs:
            grouped.setdefault(j.get('target_agent', '未指定'), []).append(j)

        pieces = []
        for agent_name, agent_jobs in grouped.items():
            title = f"🐙 <b>{agent_name}</b> ({len(agent_jobs)})"
            for j in agent_jobs:
                nr = j.get('next_run_time', '未喚醒').split('.')[0]
                schedule_text = j.get('schedule_text') or j.get('trigger', '?')
                p = j.get('prompt', '無指令')
                if len(p) > 500: p = p[:497] + "..."
                p = html.escape(p, quote=False)
                pieces.append((agent_name, title, f"  • <b>{j.get('id', '?')}</b>：{schedule_text} (下次 {nr})\n    └ 指令: <code>{p}</code>"))

        header = f"⏰ <b>喚醒任務 ({len(jobs)})</b>\n\n"
        # 以任務為單位分則：單則上限 3500 字(Telegram 3800 硬切會劈開 HTML 標籤)，整筆任務不切開，換則時重印 Agent 標題
        LIMIT = 3500
        messages, current, current_agent = [], "", None
        for agent_name, title, job_line in pieces:
            if agent_name == current_agent:
                add = "\n" + job_line
            else:
                add = ("\n\n" if current else "") + title + "\n" + job_line
            used = len(current) + (len(header) if not messages else 0)
            if current and used + len(add) > LIMIT:
                messages.append(current)
                current = ""
                add = title + "\n" + job_line
            current += add
            current_agent = agent_name
        messages.append(current)
        messages[0] = header + messages[0]
        for text in messages:
            self.notifier.notify(msg.source, 'custom', {'content': text})

    def _send_help(self, msg: MCMessage):
        from config import get_help_text
        help_text = get_help_text(CURRENT_AGENT)
        self.notifier.notify(msg.source, 'custom', {'content': help_text})

    def _send_menu(self, msg: MCMessage):
        if msg.source == 'telegram':
            kb = [[item.get('label') if isinstance(item, dict) else item for item in row] for row in CUSTOM_MENU]
            platform_kwargs = {'reply_markup': json.dumps({'keyboard': kb, 'resize_keyboard': True, 'one_time_keyboard': True})}
            self.notifier.notify(msg.source, 'custom', {'content': "📱 <b>OctoMatrix 管理選單</b>\n請選擇要執行的功能：", '_platform_kwargs': platform_kwargs})
        else:
            self.notifier.notify(msg.source, 'custom', {'content': "🎮 請發送 <code>/help</code> 查看可用指令。"})

    def _agent_blocked(self, msg, target_agent):
        """GHOST 輪替 / 修復期間 agent 無法回應;不經暫存閘的指令(餵食、玩耍)用此判斷與回覆。"""
        if msg.source in ['reaper', 'system_flush']:
            return False
        cyber_dir = os.path.join(AGENT_HOME_BASE, target_agent, 'octo_cyberbrain')
        return (os.path.exists(os.path.join(cyber_dir, '.rotation_flag'))
                or os.path.exists(os.path.join(cyber_dir, '.fix_flag')))

    def _reject_if_blocked(self, msg, target_agent):
        if not self._agent_blocked(msg, target_agent):
            return False
        if msg.source not in ['awake', 'reaper_idle', 'website']:
            self.notifier.notify(msg.source, 'custom', {'content': f'🐚 <b>{target_agent}</b> 正在喚醒深海回音，靜靜聆聽……'})
            agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
            sleepy_webm = os.path.join(agent_dir, 'avatar/emojis/sleepy.webm')
            sleepy_png = os.path.join(agent_dir, 'avatar/emojis/sleepy.png')
            sleepy_path = sleepy_webm if os.path.exists(sleepy_webm) else sleepy_png
            if os.path.exists(sleepy_path):
                self.notifier.notify_file(msg.source, sleepy_path, file_type='sticker')
        return True

    def _handle_feed(self, msg, target_agent, content):
        """餵食:驗證編號 → 計次(avatar_state/)→ 通過則先把物件 sticker 傳給使用者 → 一般注入 SOP。(與玩耍為獨立功能)"""
        import config
        import feed
        if self._reject_if_blocked(msg, target_agent):
            return True
        parts = content.split(None, 1)
        item = feed.get_item(parts[1] if len(parts) > 1 else '')
        if item is None:
            self.notifier.notify(msg.source, 'custom', {'content': f'請輸入餵食物件的編號：{feed.menu_text()}'})
            return True
        item_id, item_name = item
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        item_webm = os.path.join(agent_dir, feed.item_sticker_rel(item_id))
        if not os.path.exists(item_webm):
            if _stage_generating(target_agent):
                self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_STAGE_GENERATING.format(agent=target_agent)})
                return True
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> 還沒有準備好餵食素材，請先執行 <code>/avatar_renew</code> 重新生成形象。'})
            return True
        if not self.injector.check_session(target_agent):
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> 的視窗目前不存在，請稍後再試。'})
            return True
        status, count = feed.try_count(
            agent_dir, config.FEED_DAILY_LIMIT, config.FEED_COOLDOWN_SEC, config.FEED_COOLDOWN_COUNTS)
        overlay_rel = None
        if status == 'ok':
            self.notifier.notify_file(msg.source, item_webm, file_type='sticker')
            overlay_rel = feed.pick_overlay_rel(agent_dir, item_id)
        prompt = config.get_feed_prompt(status, count, item_name, overlay_rel, config.FEED_DAILY_LIMIT)
        self.injector.inject(prompt, target_agent)
        _reply_watch_on_inject(target_agent, msg.source)
        return True

    def _handle_play(self, msg, target_agent, content):
        """玩耍:驗證編號 → 計次(avatar_state/)→ 通過則先把物件 sticker 傳給使用者 → 一般注入 SOP。(與餵食為獨立功能)"""
        import config
        import play
        if self._reject_if_blocked(msg, target_agent):
            return True
        parts = content.split(None, 1)
        item = play.get_item(parts[1] if len(parts) > 1 else '')
        if item is None:
            self.notifier.notify(msg.source, 'custom', {'content': f'請輸入玩耍物件的編號：{play.menu_text()}'})
            return True
        item_id, item_name = item
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        item_webm = os.path.join(agent_dir, play.item_sticker_rel(item_id))
        if not os.path.exists(item_webm):
            if _stage_generating(target_agent):
                self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_STAGE_GENERATING.format(agent=target_agent)})
                return True
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> 還沒有準備好玩耍素材，請先執行 <code>/avatar_renew</code> 重新生成形象。'})
            return True
        if not self.injector.check_session(target_agent):
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> 的視窗目前不存在，請稍後再試。'})
            return True
        status, count = play.try_count(
            agent_dir, config.PLAY_DAILY_LIMIT, config.PLAY_COOLDOWN_SEC, config.PLAY_COOLDOWN_COUNTS)
        overlay_rel = None
        if status == 'ok':
            self.notifier.notify_file(msg.source, item_webm, file_type='sticker')
            overlay_rel = play.pick_overlay_rel(agent_dir, item_id)
        prompt = config.get_play_prompt(status, count, item_name, overlay_rel, config.PLAY_DAILY_LIMIT)
        self.injector.inject(prompt, target_agent)
        _reply_watch_on_inject(target_agent, msg.source)
        return True

    def _abort_avatar_renew(self, msg, target_agent):
        """中止進行中的重塑:使 Token 與續傳憑證失效;已進入階段二(憑證存在)則通知背景程序自行終止並整包還原最近一份備份。
        只有 Token(Agent 尚未上傳)時舊形象沒被動過,不還原。"""
        import glob
        import config
        COMMAND_COOLDOWNS.pop(f"{target_agent}_avatar_renew", None)  # 剛才被擋下的重塑嘗試已佔用冷卻，中止後要能立刻重來
        with avatar_stage_lock:
            had_ticket = avatar_stage_tickets.pop(target_agent, None) is not None
        had_token = avatar_tokens.pop(target_agent, None) is not None
        if not had_ticket and not had_token:
            self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_RENEW_ABORT_NONE.format(agent=target_agent)})
            return
        if had_ticket:
            try:
                with open(os.path.join(AGENT_HOME_BASE, target_agent, AVATAR_ABORT_FLAG), 'w') as f:
                    f.write(datetime.now().isoformat())
            except OSError as e:
                logger.warning(f"⚠️ [Router] 無法寫入 abort 旗標，背景程序將在下一批上傳被拒後自行結束: {e}")
            avatar_dir = os.path.join(AGENT_HOME_BASE, target_agent, "avatar")
            if glob.glob(os.path.join(avatar_dir, "history_*.zip")):
                self._restore_avatar_backup(msg, target_agent, '1', for_abort=True)
                return
        self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_RENEW_ABORTED_NO_RESTORE.format(agent=target_agent)})

    def _list_avatar_backups(self, msg, target_agent):
        import glob
        import zipfile
        avatar_dir = os.path.join(AGENT_HOME_BASE, target_agent, "avatar")
        history_zips = sorted(
            glob.glob(os.path.join(avatar_dir, "history_*.zip")),
            key=os.path.getmtime,
            reverse=True
        )
        if not history_zips:
            self.notifier.notify(msg.source, 'custom', {'content': f'📂 <b>[{target_agent}]</b> 目前沒有任何歷史頭像備份。'})
            return
            
        content_text = f"📂 <b>[{target_agent}] 歷史頭像備份列表：</b>\n\n"
        for idx, path in enumerate(history_zips, 1):
            filename = os.path.basename(path)
            size_kb = os.path.getsize(path) / 1024.0
            mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S")
            content_text += f"{idx}. <code>{filename}</code> ({size_kb:.1f} KB) - {mtime}\n"
        content_text += "\n💡 提示：使用 <code>/avatar_renew restore &lt;編號&gt;</code> (例如 <code>/avatar_renew restore 1</code>) 即可進行還原。\n⏳ 正在背景解壓並傳送各備份的 `base.webm` 或 `base.png` 預覽圖..."
        self.notifier.notify(msg.source, 'custom', {'content': content_text})

        # 遞迴解壓並傳送 preview 圖
        for idx, path in enumerate(history_zips, 1):
            filename = os.path.basename(path)
            size_kb = os.path.getsize(path) / 1024.0
            mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S")
            
            temp_preview_path = None
            try:
                with zipfile.ZipFile(path, 'r') as z:
                    target_entry = None
                    for entry in z.namelist():
                        if entry == "base.webm" or entry.endswith("/base.webm"):
                            target_entry = entry
                            break
                    if not target_entry:
                        for entry in z.namelist():
                            if entry == "base.png" or entry.endswith("/base.png"):
                                target_entry = entry
                                break
                    if target_entry:
                        ext = ".webm" if target_entry.endswith(".webm") else ".png"
                        temp_preview_path = os.path.join("/tmp", f"preview_{target_agent}_{idx}_{int(time.time())}{ext}")
                        with open(temp_preview_path, 'wb') as out_f:
                            out_f.write(z.read(target_entry))
                
                if temp_preview_path and os.path.exists(temp_preview_path):
                    caption = f"🖼️ <b>[{target_agent}] 歷史備份 #{idx} 預覽</b>\n檔案：<code>{filename}</code>\n時間：{mtime}\n大小：{size_kb:.1f} KB"
                    file_type = 'sticker' if temp_preview_path.endswith('.webm') else 'photo'
                    if file_type == 'sticker':
                        self.notifier.notify_file(msg.source, temp_preview_path, file_type=file_type)
                        self.notifier.notify(msg.source, 'custom', {'content': caption})
                    else:
                        self.notifier.notify_file(msg.source, temp_preview_path, file_type=file_type, caption=caption)
            except Exception as e:
                logger.error(f"❌ [Router] 提取備份 #{idx} 預覽圖失敗: {e}")
            finally:
                if temp_preview_path and os.path.exists(temp_preview_path):
                    try:
                        os.remove(temp_preview_path)
                    except:
                        pass

    def _restore_avatar_backup(self, msg, target_agent, restore_target, for_abort=False):
        import glob
        import zipfile
        if not restore_target:
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ 請指定要還原的備份編號或檔名，例如 <code>/avatar_renew restore 1</code>'})
            return
            
        avatar_dir = os.path.join(AGENT_HOME_BASE, target_agent, "avatar")
        history_zips = sorted(
            glob.glob(os.path.join(avatar_dir, "history_*.zip")),
            key=os.path.getmtime,
            reverse=True
        )
        
        target_zip = None
        try:
            idx = int(restore_target)
            if 1 <= idx <= len(history_zips):
                target_zip = history_zips[idx - 1]
        except ValueError:
            pass
            
        if not target_zip:
            for path in history_zips:
                if os.path.basename(path) == restore_target or os.path.basename(path).replace(".zip", "") == restore_target:
                    target_zip = path
                    break
                    
        if not target_zip:
            self.notifier.notify(msg.source, 'custom', {'content': f'❌ 找不到指定的備份檔: <code>{restore_target}</code>。請使用 <code>/avatar_renew list</code> 查看。'})
            return
            
        try:
            base_png_file = os.path.join(avatar_dir, "base.png")
            base_webm_file = os.path.join(avatar_dir, "base.webm")
            if not for_abort and (os.path.exists(base_png_file) or os.path.exists(base_webm_file)):  # abort 時目前是半套狀態，不備份
                timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                current_backup = os.path.join(avatar_dir, f"history_{timestamp_str}.zip")
                
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip_file:
                    tmp_zip_name = tmp_zip_file.name
                with zipfile.ZipFile(tmp_zip_name, 'w', zipfile.ZIP_DEFLATED) as hz:
                    for root, dirs, files in os.walk(avatar_dir):
                        for file in files:
                            if file.startswith("history_") and file.endswith(".zip"):
                                continue
                            file_path = os.path.join(root, file)
                            arcname = os.path.relpath(file_path, avatar_dir)
                            hz.write(file_path, arcname)
                import shutil
                shutil.move(tmp_zip_name, current_backup)
                
            for root, dirs, files in os.walk(avatar_dir, topdown=False):
                for file in files:
                    if file.startswith("history_") and file.endswith(".zip"):
                        continue
                    os.remove(os.path.join(root, file))
                for d in dirs:
                    dir_path = os.path.join(root, d)
                    try:
                        os.rmdir(dir_path)
                    except:
                        pass
                        
            with zipfile.ZipFile(target_zip, 'r') as z:
                z.extractall(avatar_dir)

            if for_abort:  # 中止時用掉的這份備份就是重塑前的狀態，還原後目前形象與它相同，留著會在 list 多出一個重複的「新版」，再重塑又備一份，5 個名額被同一版占滿、更早的舊形象被擠掉；刪掉，下次重塑會重新備份
                try: os.remove(target_zip)
                except OSError as e: logger.warning(f"⚠️ [Router] abort 後無法刪除已用掉的備份 {target_zip}: {e}")

            history_zips = sorted(
                glob.glob(os.path.join(avatar_dir, "history_*.zip")),
                key=os.path.getmtime
            )
            while len(history_zips) > 5:
                oldest = history_zips.pop(0)
                os.remove(oldest)
                
            if for_abort:
                import config
                self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_RENEW_ABORTED.format(agent=target_agent)})
            else:
                self.notifier.notify(msg.source, 'custom', {'content': f'✅ <b>[{target_agent}]</b> 頭像已成功從 <code>{os.path.basename(target_zip)}</code> 還原！'})
            
        except Exception as e:
            logger.error(f"❌ [Router] 還原頭像失敗: {e}")
            self.notifier.notify(msg.source, 'custom', {'content': f'❌ <b>[{target_agent}]</b> 還原頭像失敗: {str(e)}'})

app = Flask(__name__)
notifier = MatrixNotifier()
awake = AwakeManager()
injector = AtomicInjector(TMUX_SESSION_NAME)
handler = CommandHandler(injector, notifier, awake)

# 注入後 REPLY_WATCH_SECONDS 秒內若該 agent 沒有任何文字 /notify，就對它注入一次提醒並記 log（不硬擋、不重試）。
# 每個 agent 一個 Timer；任何來源對該 agent 的注入都會取代上一輪計時，只有要求文字回覆的來源(REPLY_WATCH_SOURCES)才起算新計時。
REPLY_WATCH_SECONDS = 120
REPLY_WATCH_SOURCES = ('telegram', 'discord', 'slack', 'octo_app', 'awake', 'reaper_idle', 'system_flush')
_reply_watch = {}
_reply_watch_last = None
_reply_watch_lock = threading.Lock()

def _reply_watch_cancel_locked(agent):
    st = _reply_watch.get(agent)
    if st and st['timer']:
        st['timer'].cancel()
        st['timer'] = None

def _reply_watch_cancel_agent(agent):
    with _reply_watch_lock:
        _reply_watch_cancel_locked(agent)

def _reply_watch_on_inject(agent, source):
    global _reply_watch_last
    with _reply_watch_lock:
        st = _reply_watch.setdefault(agent, {'seq': 0, 'timer': None})
        _reply_watch_cancel_locked(agent)
        st['seq'] += 1
        if source not in REPLY_WATCH_SOURCES:
            return
        t = threading.Timer(REPLY_WATCH_SECONDS, _reply_watch_fire, args=(agent, st['seq']))
        t.daemon = True
        st['timer'] = t
        _reply_watch_last = agent
        t.start()

def _reply_watch_text_sent(agent):
    with _reply_watch_lock:
        # 舊版 notifier 沒帶 agent_name 時的退路：取消最近一次起算的 agent
        target = agent if agent in _reply_watch else _reply_watch_last
        if target:
            _reply_watch_cancel_locked(target)

def _reply_watch_fire(agent, seq):
    with _reply_watch_lock:
        st = _reply_watch.get(agent)
        # cancel 來不及擋下已開始執行的回呼時，以 timer 已清空或序號過時作防呆
        if not st or st['seq'] != seq or st['timer'] is None:
            return
        st['timer'] = None
    logger.warning(f"⚠️ [Router] {agent} 注入後 {REPLY_WATCH_SECONDS} 秒內未發文字，已注入提醒")
    try:
        handler.injector.inject(f"{SYS_PREFIX} 你剛才的回覆文字沒有透過 matrix_notifier.py 發送，直出文字用戶看不到。請補答用戶最近一則訊息或當前狀態回報。", agent, interrupt_first=False)
    except Exception as e:
        logger.error(f"❌ [Router] 注入回覆提醒失敗: {e}")

@app.route('/awake/jobs/register', methods=['POST'])
def awake_register():
    data = request.get_json(); return jsonify(awake.register_job(data))
@app.route('/awake/jobs/<job_id>', methods=['DELETE'])
def awake_delete(job_id): return jsonify(awake.delete_job(job_id))
@app.route('/awake/jobs/<job_id>', methods=['PUT'])
def awake_update(job_id):
    data = request.get_json(); return jsonify(awake.update_job(job_id, data))
@app.route('/awake/jobs', methods=['GET'])
def awake_list(): return jsonify(awake.list_jobs())

@app.route('/notify', methods=['POST'])
def notify_proxy():
    data = request.get_json()
    reply_ctx.agent = None
    ctx = data.get('context', {})
    if data.get('platform') == 'octo_app' and data.get('agent_name'):
        ctx.setdefault('_platform_kwargs', {})['agent'] = data['agent_name']      # App 依此放進對應聊天室
    if data.get('platform') == 'octo_app':
        ctx.setdefault('_platform_kwargs', {})['fmt'] = 'md'                      # agent 經 matrix_notifier 發的是 Markdown;router 自組訊息預設為 Telegram HTML 子集
    success = notifier.notify(data.get('platform') or _default_platform(), data.get('template_id', 'custom'), ctx, data.get('target_id'))
    # 2026-07-31：內部發送失敗時回傳 502，而非一律 200。body 的 status 欄位本來就已標記成敗，
    # 呼叫端 (matrix_notifier.py) 也已改為同時檢查 status_code 與 body status，這裡讓 HTTP
    # 語意本身也如實反映內部結果，屬防禦性補強，不影響既有呼叫端判斷邏輯。
    if success:
        _reply_watch_text_sent(data.get('agent_name'))
    return jsonify({"status": "success" if success else "failed"}), 200 if success else 502

@app.route('/notify_file', methods=['POST'])
def notify_file_proxy():
    reply_ctx.agent = None
    p = request.form.get('platform') or _default_platform(); ft = request.form.get('file_type', 'document'); c = request.form.get('caption', ''); tid = request.form.get('target_id')
    if 'file' not in request.files: return jsonify({"status": "failed", "error": "No file"}), 400
    file = request.files['file']
    # 個人使用服務、router 已鎖 127.0.0.1，僅過濾路徑穿越相關的危險字元(/ \ 控制字元)，
    # 其餘 Unicode 字元(含中日韓檔名)原樣保留；uuid 前綴避免併發請求檔名互相覆寫
    orig_base, orig_ext = os.path.splitext(file.filename or '')
    safe_ext = ''.join(c for c in orig_ext if c.isalnum() or c == '.')[:10]
    safe_base = ''.join(c for c in orig_base.replace('/', '_').replace('\\', '_') if ord(c) >= 32).strip().strip('.')
    safe_name = (safe_base or 'upload') + safe_ext
    temp = os.path.join('/tmp', f"{uuid.uuid4().hex}_{safe_name}")
    file.save(temp)
    try:
        success = notifier.notify_file(p, temp, ft, c, tid, display_name=safe_name, agent=request.form.get('agent_name'), fmt='md' if p == 'octo_app' else None); os.remove(temp)
        # 貼圖不算已回覆;文件、照片、影片、音訊(通常帶說明文字)算已回覆
        if success and ft != 'sticker':
            _reply_watch_text_sent(request.form.get('agent_name'))
        return jsonify({"status": "success" if success else "failed"}), 200 if success else 502
    except Exception as e:
        if os.path.exists(temp): os.remove(temp)
        return jsonify({"status": "failed", "error": str(e)}), 500

@app.route('/health', methods=['GET'])
def health(): return jsonify({"status": "healthy"}), 200

@app.route('/telegram_webhook', methods=['POST'])
def proxy_telegram_webhook():
    try:
        data = request.get_data(); headers = {k: v for k, v in request.headers if k != 'Host'}
        # 🚀 放寬 timeout 至 60 秒，避免圖片下載耗時觸發 Telegram 重試機制
        resp = requests.post(f"http://127.0.0.1:{TELEGRAM_GATEWAY_PORT}/telegram_webhook", data=data, headers=headers, timeout=60)
        return (resp.content, resp.status_code, resp.headers.items())
    except Exception as e: return jsonify({"status": "failed", "error": str(e)}), 500

@app.route('/status', methods=['GET'])
def get_status():
    return jsonify({
        "status": "healthy",
        "current_agent": CURRENT_AGENT,
        "active_agents": [a['name'] for a in AGENTS]
    }), 200

@app.route('/inter-agent/message', methods=['POST'])
def inter_agent_message():
    """
    接收 Agent 之間的橫向通訊請求，並透過 Injector 物理注入至目標 Tmux。
    """
    data = request.get_json()
    if not data:
        return jsonify({"status": "failed", "error": "Invalid JSON"}), 400
        
    source = data.get('source')
    target_agent = data.get('target_agent')
    message = data.get('message')
    
    if not source or not target_agent or not message:
        return jsonify({"status": "failed", "error": "Missing required fields: 'source', 'target_agent', 'message'"}), 400

    # target_agent 會直接組成檔案路徑，必須是 config 已註冊的 Agent(完全相等)，否則拒絕
    if target_agent not in [a['name'] for a in AGENTS]:
        return jsonify({"status": "failed", "error": "Unknown target_agent"}), 400
        
    logger.info(f"🔄 [Inter-Agent] 收到橫向通訊請求 | 來源: {source} -> 目標: {target_agent}")
    
    agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
    flag_file = os.path.join(agent_dir, 'octo_cyberbrain', '.rotation_flag')
    pending_agent_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_agent.txt')

    # 封裝 AGENT_INTERCOM_SOP (將發送方與內容組合為完整 System Prompt)
    import config
    if config.HARNESS_COOLDOWN_SEC > 0 and not check_cooldown(target_agent, 'harness_cooldown_intercom', config.HARNESS_COOLDOWN_SEC):
        formatted_message = f"\n來自 {source} 的訊息:\n{message}"
    else:
        from config import get_agent_intercom_sop
        formatted_message = get_agent_intercom_sop(source, message)

    if os.path.exists(flag_file):
        try:
            with open(pending_agent_file, 'a', encoding='utf-8') as f:
                if os.path.exists(pending_agent_file) and os.path.getsize(pending_agent_file) > 0:
                    f.write("\n\n")
                f.write(formatted_message)
            logger.info(f"👻 [Inter-Agent] {target_agent} 正在重整，訊息已暫存至 pending_agent.txt")
            return jsonify({"status": "success", "message": "queued in pending_agent.txt"}), 200
        except Exception as e:
            logger.error(f"❌ [Router] 寫入 pending_agent 暫存檔失敗: {e}")

    # 調用 AtomicInjector 進行物理按鍵注入
    # 強制 interrupt_first=False，保留 User 的絕對中斷特權，Agent 訊息僅能排隊
    success = handler.injector.inject(formatted_message, target_agent, interrupt_first=False)
    if success:
        _reply_watch_cancel_agent(target_agent)
    
    return jsonify({"status": "success" if success else "failed"}), 200

@app.route('/inject', methods=['POST'])
def inject():
    data = request.get_json()
    meta = data.get('metadata') or {}
    if meta.get('target_agent') is not None:           # 驗證注入目標必須是已註冊的奧可托(並正規化大小寫)
        canonical = next((a['name'] for a in AGENTS if a['name'].lower() == str(meta['target_agent']).lower()), None)
        if canonical is None:
            return jsonify({"status": "failed", "error": "unknown target_agent"}), 400
        meta['target_agent'] = canonical
    msg = MCMessage(source=data['source'], user_id=data['user_id'], username=data.get('username', 'User'), content=data['content'], metadata=meta)
    reply_ctx.inject_result = None
    
    # 📸 多媒體路徑日誌
    if 'local_path' in msg.metadata:
        logger.info(f"📸 [Router] 接收到多媒體訊息: {msg.metadata['local_path']} (Source: {msg.source})")
        
    try:
        success = handler.handle(msg)
        result = getattr(reply_ctx, 'inject_result', None)
    finally:
        reply_ctx.agent = None          # Flask 執行緒會被重複使用，避免殘留到下一個請求
        reply_ctx.inject_result = None
    resp = {"status": "success" if success else "failed"}
    if msg.source == 'website' and result:       # 官網注入:回報被接受或被擋下的原因(accepted/cooldown/blocked/generating),其他來源的回應不變
        resp["result"] = result
    return jsonify(resp), 200

def _avatar_params_module():
    path = os.path.join(script_dir, 'tools', 'avatar')
    if path not in sys.path:
        sys.path.insert(0, path)
    import octo_avatar_params
    return octo_avatar_params


@app.route('/api/internal/avatar/params', methods=['GET'])
def get_avatar_params():
    """官網讀回形象參數:只讀固定路徑 agent_home/<名字>/avatar/avatar_params.json(生成器依實際參數寫的),驗證並標準化後回傳,無副作用。"""
    agent_name = request.args.get('agent', '')
    if agent_name not in [a['name'] for a in AGENTS]:
        return jsonify({"status": "failed", "error": "Unknown agent"}), 400
    path = os.path.join(AGENT_HOME_BASE, agent_name, 'avatar', 'avatar_params.json')
    if os.path.islink(path) or not os.path.isfile(path):
        return jsonify({"status": "none"}), 404
    try:
        mtime = int(os.path.getmtime(path))
        with open(path, 'rb') as f:
            raw = f.read(4097)
    except OSError as e:
        logger.warning(f"⚠️ [Router] 讀取 {agent_name} 的 avatar_params.json 失敗: {e}")
        return jsonify({"status": "failed", "error": "read failed"}), 500
    P = _avatar_params_module()
    params, errors = P.parse_and_validate(raw)
    if errors:
        return jsonify({"status": "invalid", "errors": errors, "updated_at": mtime}), 422
    return jsonify({"status": "success", "agent": agent_name, "params": params, "updated_at": mtime, "cv": params.get('cv', '')}), 200


@app.route('/api/internal/avatar/update', methods=['POST'])
def update_avatar():
    try:
        agent_name = request.form.get('agent_name')
        token = request.form.get('token', '')
        archive = request.files.get('archive')
        
        if not agent_name or not archive:
            return jsonify({"status": "failed", "error": "Missing agent_name or archive"}), 400

        # agent_name 會直接組成檔案路徑，必須是 config 已註冊的 Agent(完全相等)，否則拒絕
        if agent_name not in [a['name'] for a in AGENTS]:
            return jsonify({"status": "failed", "error": "Unknown agent"}), 400
            
        avatar_dir = os.path.join(AGENT_HOME_BASE, agent_name, "avatar")
        base_png_file = os.path.join(avatar_dir, "base.png")
        base_webm_file = os.path.join(avatar_dir, "base.webm")
        
        # [機制判斷] 檢查是否為「首刷無頭像」狀態
        is_first_blood = not (os.path.exists(base_png_file) or os.path.exists(base_webm_file))
        
        if is_first_blood:
            # [豁免放行] 首刷期間不強制要求 Token
            logger.info(f"✨ [Router] Agent '{agent_name}' 處於首刷無頭像狀態，豁免 Token 校驗。")
        else:
            # [嚴格審核] 已有頭像，啟動嚴格驗證
            token_data = avatar_tokens.get(agent_name)
            if not token_data or token_data["token"] != token:
                logger.warning(f"❌ [Router] Agent '{agent_name}' 更新 Avatar 失敗：Token 無效或缺失。")
                return jsonify({"status": "failed", "error": "Unauthorized: Invalid or missing token"}), 401
            if datetime.now() > token_data["expires_at"]:
                logger.warning(f"❌ [Router] Agent '{agent_name}' 更新 Avatar 失敗：Token 已過期。")
                return jsonify({"status": "failed", "error": "Unauthorized: Token expired"}), 401
                
            # 驗證成功，立刻銷毀 Token (Burn)
            del avatar_tokens[agent_name]
            logger.info(f"🔥 [Router] Agent '{agent_name}' Token 校驗通過，已立刻銷毀 Token。")
            
        # [備份舊有 Avatar - 保留 5 代]
        if os.path.exists(avatar_dir) and not is_first_blood:
            try:
                import glob
                import shutil
                import zipfile
                timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                history_zip_path = os.path.join(avatar_dir, f"history_{timestamp_str}.zip")
                
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip_file:
                    tmp_zip_name = tmp_zip_file.name
                
                with zipfile.ZipFile(tmp_zip_name, 'w', zipfile.ZIP_DEFLATED) as hz:
                    for root, dirs, files in os.walk(avatar_dir):
                        for file in files:
                            if file.startswith("history_") and file.endswith(".zip"):
                                continue
                            file_path = os.path.join(root, file)
                            arcname = os.path.relpath(file_path, avatar_dir)
                            hz.write(file_path, arcname)
                
                shutil.move(tmp_zip_name, history_zip_path)
                logger.info(f"💾 [Router] 已備份舊頭像至 {history_zip_path}")
                
                history_zips = sorted(
                    glob.glob(os.path.join(avatar_dir, "history_*.zip")),
                    key=os.path.getmtime
                )
                while len(history_zips) > 5:
                    oldest = history_zips.pop(0)
                    os.remove(oldest)
                    logger.info(f"🗑️ [Router] 清理最舊的備份檔: {oldest}")
            except Exception as e:
                logger.error(f"⚠️ [Router] 備份舊 Avatar 失敗: {e}")

        # [高權解包代寫] 讀取 ZIP 並覆蓋解壓縮至 avatar/ 目錄
        import zipfile
        import io
        zip_bytes = archive.read()
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            os.makedirs(avatar_dir, exist_ok=True)
            # 安全性檢查：防止 Zip Slip 漏洞
            for member in z.namelist():
                filename = os.path.basename(member)
                if not filename:
                    continue  # 忽略目錄項
                # 限制解壓出來的檔案只能寫在 avatar_dir 之下，不允許相對路徑逃逸
                target_path = os.path.abspath(os.path.join(avatar_dir, member))
                if not target_path.startswith(os.path.abspath(avatar_dir)):
                    logger.warning(f"⚠️ [Router] 偵測到潛在的 Zip Slip 攻擊，拒絕解壓外部路徑: {member}")
                    return jsonify({"status": "failed", "error": "Invalid zip entry path"}), 400
            # 階段一(只含 base + 表情):舊 avatar 的餵食/玩耍素材與新形象不符，先清除(舊版已在上面備份)，
            # 由階段二憑續傳憑證分批重建；舊版生成器(zip 內仍含 food/、toy/)則照舊整包解包、不發憑證。
            import shutil
            import feed
            has_item_assets = any(m.startswith(('food/', 'toy/')) for m in z.namelist())
            if not has_item_assets:
                for layout in feed.octo_items.LAYOUT.values():
                    item_dir = os.path.join(avatar_dir, layout['dir'])
                    if os.path.isdir(item_dir):  # 只清內容、保留目錄本身(setup_agent_env 建立時設好的擁有者與權限)
                        for name in os.listdir(item_dir):
                            path = os.path.join(item_dir, name)
                            try:
                                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                            except OSError:
                                pass
            z.extractall(avatar_dir)

        logger.info(f"✅ [Router] Agent '{agent_name}' Avatar 檔案成功解包並寫入目錄。")
        if has_item_assets:
            with avatar_stage_lock:
                avatar_stage_tickets.pop(agent_name, None)
            return jsonify({"status": "success"}), 200
        stage_ticket = _issue_stage_ticket(agent_name)  # 同時使該 Agent 上一輪未完成的憑證失效
        return jsonify({"status": "success", "stage_ticket": stage_ticket}), 200
        
    except Exception as e:
        logger.error(f"❌ [Router] 更新 Avatar 過程中發生異常: {e}")
        return jsonify({"status": "failed", "error": str(e)}), 500


def _notify_primary(text, agent_name=None):
    """背景執行緒(不在某則使用者訊息的處理流程內)主動通知用戶：送到最後一次對話的平台(.last_source)，
    找不到、或該平台沒啟用，就退回有啟用的通道(Telegram 優先，其次 Octo App)。"""
    platform = None
    try:
        with open(os.path.join(script_dir, '.last_source'), 'r') as f:
            platform = json.load(f).get('platform')
    except Exception:
        pass
    if not platform or not _platform_enabled(platform):
        platform = _default_platform()
    ctx = {'content': text}
    if platform == 'octo_app' and agent_name:
        ctx['_platform_kwargs'] = {'agent': agent_name}
    return notifier.notify(platform, 'custom', ctx)


def _stage_notify_completed(agent_name, st, avatar_dir):
    """餵食/玩耍各自『全部物件單體都已存在』且本輪尚未通知，就由 router 直接發一則系統文案給用戶（不經 Agent）。
    同一物件先寫疊加檔、最後寫單體檔，因此單體存在即代表該物件齊備。"""
    import config
    import feed
    for kind in ('feed', 'play'):
        if kind in st["notified"]:
            continue
        if all(os.path.exists(os.path.join(avatar_dir, feed.octo_items.item_rel(kind, i))) for i in feed.octo_items.IDS[kind]):
            st["notified"].add(kind)
            _notify_primary(config.AVATAR_STAGE_READY[kind].format(agent=agent_name), agent_name)


@app.route('/api/internal/avatar/stage', methods=['POST'])
def stage_avatar():
    """階段二：背景生成器憑續傳憑證分批上傳餵食/玩耍素材(只允許 food/、toy/ 底下的 webm)。"""
    import io
    import zipfile
    import feed
    try:
        agent_name = request.form.get('agent_name', '')
        ticket = request.form.get('ticket', '')
        final = request.form.get('final') == '1'
        archive = request.files.get('archive')
        if not agent_name or not ticket or not archive:
            return jsonify({"status": "failed", "error": "Missing agent_name, ticket or archive"}), 400

        with avatar_stage_lock:
            st = avatar_stage_tickets.get(agent_name)
            now = datetime.now()
            if not st or not secrets.compare_digest(st["ticket"], ticket):
                return jsonify({"status": "failed", "error": "Unauthorized: invalid ticket"}), 401
            if now > st["expires_at"] or now > st["max_expires_at"]:
                del avatar_stage_tickets[agent_name]
                return jsonify({"status": "failed", "error": "Unauthorized: ticket expired"}), 401
            if st["batches"] >= STAGE_MAX_BATCHES:
                del avatar_stage_tickets[agent_name]
                return jsonify({"status": "failed", "error": "Too many batches"}), 403

        raw = archive.read(STAGE_MAX_BATCH_BYTES + 1)
        if len(raw) > STAGE_MAX_BATCH_BYTES:
            return jsonify({"status": "failed", "error": "Batch too large"}), 400
        avatar_dir = os.path.join(AGENT_HOME_BASE, agent_name, "avatar")
        alone_files = {feed.octo_items.item_rel(k, i) for k, ids in feed.octo_items.IDS.items() for i in ids}
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if not infos or len(infos) > STAGE_MAX_BATCH_FILES:
                return jsonify({"status": "failed", "error": "Invalid batch file count"}), 400
            for i in infos:
                if not STAGE_FILE_RE.match(i.filename) or i.file_size > STAGE_MAX_FILE_BYTES:
                    return jsonify({"status": "failed", "error": f"Invalid batch entry: {i.filename}"}), 400
            blobs = []
            for i in infos:
                with z.open(i) as f:
                    data = f.read(STAGE_MAX_FILE_BYTES + 1)
                if len(data) > STAGE_MAX_FILE_BYTES:
                    return jsonify({"status": "failed", "error": f"Entry too large: {i.filename}"}), 400
                blobs.append((i.filename, data))
        # 驗憑證、寫檔、計數在同一把鎖內完成：abort / 新一輪重塑取消憑證時不會有批次在其後才落檔
        with avatar_stage_lock:
            st = avatar_stage_tickets.get(agent_name)
            if not st or not secrets.compare_digest(st["ticket"], ticket):
                return jsonify({"status": "failed", "error": "Unauthorized: invalid ticket"}), 401
            # 疊加檔先寫、單體檔最後寫；每檔先寫暫存再原子替換
            for rel, data in sorted(blobs, key=lambda b: b[0] in alone_files):
                dest = os.path.join(avatar_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                tmp = os.path.join(os.path.dirname(dest), f".{os.path.basename(dest)}.tmp")
                with open(tmp, 'wb') as f:
                    f.write(data)
                os.chmod(tmp, 0o644)
                os.replace(tmp, dest)
            st["batches"] += 1
            st["expires_at"] = datetime.now() + STAGE_TICKET_ROLLING
            _stage_notify_completed(agent_name, st, avatar_dir)
            if final:
                del avatar_stage_tickets[agent_name]
        return jsonify({"status": "success"}), 200
    except Exception as e:
        logger.error(f"❌ [Router] 階段上傳素材異常: {e}")
        return jsonify({"status": "failed", "error": str(e)}), 500


def _platform_enabled(platform):
    import config
    return bool(config.PLATFORMS_ENABLED.get(platform))


def _default_platform():
    """沒有指定平台時的預設通道：config 的 default_primary_channel 有啟用就用它，否則退回有啟用的通道(Telegram 優先，其次 Octo App)，都沒有就 Telegram。"""
    import config
    primary = getattr(config, 'DEFAULT_PRIMARY_CHANNEL', 'telegram')
    for p in (primary, 'telegram', 'octo_app'):
        if _platform_enabled(p):
            return p
    return 'telegram'


def _normalize_last_source():
    """啟動時檢查 .last_source:記錄的通道已不是啟用狀態(例如官網把訂閱從雙通道切回單通道,只改設定檔再重啟 router),
    就改寫成目前可用的主通道,並丟掉舊通道的 user_id/channel_id,否則 matrix_notifier 會把舊通道的編號當成新通道的目標。
    記錄的通道仍有效時不動(雙通道並存時單純重啟不會把用戶最後所在的通道重置)。"""
    import config
    path = os.path.join(script_dir, '.last_source')
    try:
        with open(path, 'r') as f:
            src = json.load(f)
    except Exception:
        return
    enabled = config.PLATFORMS_ENABLED
    old = src.get('platform') if isinstance(src, dict) else None
    if old and enabled.get(old):
        return
    primary = getattr(config, 'DEFAULT_PRIMARY_CHANNEL', 'telegram')
    target = next((c for c in [primary] + list(enabled) if enabled.get(c)), None)
    if not target:
        return
    try:
        with open(path, 'w') as f:
            json.dump({'platform': target, 'timestamp': datetime.now().isoformat()}, f)
        logger.info('[Router] .last_source 的通道 {} 已停用,改為 {}'.format(old, target))
    except OSError:
        pass


if __name__ == '__main__':
    _normalize_last_source()
    awake.start()
    app.run(host=ROUTER_HOST, port=ROUTER_PORT)
