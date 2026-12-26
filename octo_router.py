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
🔄 OctoMatrix Router (octo_router.py) - Ultimate Stable Feature Parity Version (Fix Loop Recursion)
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

# Logs are kept in logs/ under the project root (created automatically at service start); fall back to /tmp only if it cannot be created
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
# Defaults to localhost only (127.0.0.1); only Docker-containerized deployments
# need external (0.0.0.0), overridden by the deployment layer via env var
ROUTER_HOST = os.getenv('ROUTER_HOST', '127.0.0.1')
script_dir = os.path.dirname(os.path.abspath(__file__))
AGENT_HOME_BASE = os.path.join(script_dir, 'agent_home')

# Temporary Avatar update Token, format: { agent_name: {"token": "...", "expires_at": datetime} }
avatar_tokens = {}

# "Resume ticket" for the staged upload of the feed/play assets: issued after stage one (base + expressions) is uploaded successfully with the Token; the background process uses it to upload the webm files under
# food/ and toy/ in batches; its permission is narrower than the Token's, its validity is extended on a rolling basis after each successful batch, and it expires with the last batch (final) or when a limit is exceeded.
# Format: { agent_name: {"ticket": "...", "expires_at": datetime, "max_expires_at": datetime, "batches": int, "notified": set} }
avatar_stage_tickets = {}
avatar_stage_lock = threading.Lock()
STAGE_TICKET_ROLLING = timedelta(minutes=10)    # after each successful batch the validity is extended to "now + 10 minutes"
STAGE_TICKET_MAX_AGE = timedelta(minutes=60)    # absolute upper limit
STAGE_MAX_BATCHES = 40                          # one round expects 16 batches (feed 8 + play 8), leaving room for retries
STAGE_MAX_BATCH_FILES = 8                       # one batch expects 4 files
STAGE_MAX_FILE_BYTES = 2 * 1024 * 1024
STAGE_MAX_BATCH_BYTES = 8 * 1024 * 1024
STAGE_FILE_RE = re.compile(r'^(food|toy)/[A-Za-z0-9_\-]+\.webm$')
AVATAR_ABORT_FLAG = '.avatar_abort'             # abort-reshape flag (placed under agent_home); the background generator terminates itself and deletes the flag when it sees it


def _issue_stage_ticket(agent_name):
    now = datetime.now()
    ticket = secrets.token_urlsafe(24)
    # The abort flag the router wrote when the previous round was aborted: the generator runs under the Agent account and cannot delete a file owned by the router account in the sticky agent_home,
    # so a leftover flag would make the watchdog kill the new round's stage two as soon as it starts. Only the flag's owner (the router) can delete it, so it is cleared when a new ticket is issued (before stage two starts).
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
    """Whether the Agent has a valid resume ticket (the assets are being generated in the background)."""
    with avatar_stage_lock:
        st = avatar_stage_tickets.get(agent_name)
        return bool(st) and datetime.now() <= st["expires_at"] and datetime.now() <= st["max_expires_at"]

# Solidify port information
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
            # Pi needs no busy check and Ctrl-C does not apply; interrupt with Escape only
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
                    logger.error(f"❌ [Injector] Cannot find Tmux window: {agent_name}")
                    return False
                target = f"{self.session_name}:{agent_name}"

                if interrupt_first:
                    # 🚀 State-aware interruption for Codex, unconditional for others
                    self.send_interrupt(agent_name)

                escaped = content.replace('!', '！').replace('$', '\\$')

                # 🚀 Physical injection hardening: text and Enter physically separated
                subprocess.run(['tmux', 'send-keys', '-t', target, '\x1b[200~'])
                subprocess.run(['tmux', 'send-keys', '-t', target, '-l', '--', escaped], check=True)
                subprocess.run(['tmux', 'send-keys', '-t', target, '\x1b[201~'])
                time.sleep(1.2)
                subprocess.run(['tmux', 'send-keys', '-t', target, 'Enter'], check=True)

                # 🚀 Force execution of double Enter protocol
                time.sleep(1.2)
                subprocess.run(['tmux', 'send-keys', '-t', target, 'Enter'], check=True)
                self.last_inject_time = time.time()
                return True
            except Exception as e:
                logger.error(f"❌ [Injector] Physical injection failed: {e}")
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
        reply_ctx.agent = target_agent      # Octo App: replies the router composes itself go into the same chat room

        # 1. Handle waiting for input state (non-recursive)
        if msg.user_id in USER_STATES:
            state = USER_STATES[msg.user_id]
            content = state['command_template'].replace('{input}', content)
            del USER_STATES[msg.user_id]

        # 2. Handle menu label translation (non-recursive)
        for row in CUSTOM_MENU:
            for item in row:
                label = item.get('label') if isinstance(item, dict) else item
                if content == label:
                    command = item.get('command', '')
                    if '{input}' in command:
                        USER_STATES[msg.user_id] = {'command_template': command}
                        self.notifier.notify(msg.source, 'custom', {'content': item.get('prompt', 'Please enter content:')})
                        return True
                    content = command # Physical content replacement, execute downward, no recursion

        cmd_content = content.lower().strip()

        def is_cmd(c, name): return c == name or c.startswith(name + ' ')

        # Record the channel the user is on (.last_source): any input from the user themself on a channel (plain message, command, voice, file, button) counts,
        # so the Agent's later replies and background notifications follow the user. It must come before the command branches, otherwise commands like /feed and /play
        # return early without updating it. System sources (awake, reaper, system_flush) are not in the list and never write it.
        if msg.source in ['telegram', 'discord', 'slack', 'octo_app']:
            source_file = os.path.join(script_dir, '.last_source')
            try:
                source_data = {'platform': msg.source, 'user_id': msg.user_id, 'username': msg.username, 'timestamp': datetime.now().isoformat()}
                with open(source_file, 'w') as f: json.dump(source_data, f)
            except: pass

        # 3. Core command handling branches
        interfering_cmds = ['/interrupt', '/sys_refresh']
        is_interfering = cmd_content in interfering_cmds or is_cmd(cmd_content, '/inspect') or is_cmd(cmd_content, '/fix') or is_cmd(cmd_content, '/avatar_renew')

        if is_interfering:
            flag_file = os.path.join(AGENT_HOME_BASE, target_agent, 'octo_cyberbrain', '.rotation_flag')
            if os.path.exists(flag_file) and msg.source not in ['reaper', 'system_flush']:
                self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> System is undergoing GHOST deep reorganization, please wait until reset completes before executing window-interfering commands.'})
                return True

        if is_cmd(cmd_content, '/switch'):
            parts = content.split()
            if len(parts) > 1:
                target = parts[1].lower()
                found = next((a for a in AGENTS if a['name'].lower() == target), None)
                if found:
                    CURRENT_AGENT = found['name']
                    self.notifier.notify(msg.source, 'custom', {'content': f'🫧 <code>{CURRENT_AGENT}</code> is waiting for your call'})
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
                self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> Operation cooling down, please try again later.'})
                return True
            target_info = get_agent_info(target_agent)
            engine = target_info.get('engine', '').lower() if target_info else 'gemini'
            if engine == 'pi':
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "Escape"], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🛑 Interrupt signal sent to <b>[{target_agent}]</b>'})
            elif engine == 'codex':
                target = f'{TMUX_SESSION_NAME}:{target_agent}'
                res = subprocess.run(['tmux', 'capture-pane', '-p', '-t', target], capture_output=True, text=True)
                lines = [line for line in res.stdout.split('\n') if line.strip()]
                if 'Working (' in '\n'.join(lines[-20:]):
                    subprocess.run(['tmux', 'send-keys', '-t', target, "C-c"], check=False)
                    time.sleep(0.5)
                    subprocess.run(['tmux', 'send-keys', '-t', target, "Escape"], check=False)
                    self.notifier.notify(msg.source, 'custom', {'content': f'🛑 Interrupt signal sent to <b>[{target_agent}]</b>'})
                else:
                    self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>[{target_agent}]</b> is idle. Interrupt bypassed.'})
            else:
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "C-c"], check=False)
                time.sleep(0.5)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{target_agent}', "Escape"], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🛑 Interrupt signal sent to <b>[{target_agent}]</b>'})
            return True
        elif is_cmd(cmd_content, '/sys_refresh'):
            parts = cmd_content.split(' ', 1)
            refresh_target = parts[1].strip() if len(parts) > 1 else target_agent
            agents_to_refresh = [a['name'] for a in AGENTS] if refresh_target == 'all' else [refresh_target]
            
            for t_agent in agents_to_refresh:
                if not check_cooldown(t_agent, 'sys_refresh'):
                    self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{t_agent}]</b> Operation cooling down, please try again later.'})
                    continue
                target_info = get_agent_info(t_agent)
                engine = target_info.get('engine', '').lower() if target_info else 'gemini'
                usecase = target_info.get('usecase', 'No description') if target_info else 'No description'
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
                        collab_context_lines.append(f"- Team: {grp.get('name')} ({grp.get('description', '')})")
                        collab_context_lines.append("  Team member responsibilities:")
                        roles = grp.get('roles', {})
                        for member, role in roles.items():
                            marker = " (You)" if member == t_agent else ""
                            collab_context_lines.append(f"  * {member}{marker}: {role}")
                        collab_context_lines.append("")
                collab_context = "\n".join(collab_context_lines) if collab_context_lines else "No specific collaboration team configuration."
    
                template_path = os.path.join(script_dir, 'agent_rule_gen_template.txt')
                try:
                    with open(template_path, 'r', encoding='utf-8') as f:
                        gen_template = f.read()
                    # /sys_refresh only rebuilds an existing agent's spec files; it isn't
                    # first-time creation, so it shouldn't re-trigger the avatar generation
                    # task every time. Keep the full template (including this section) only
                    # for setup_agent_env.py's first-time creation flow (Kenzan asked this
                    # be excluded on 2026-08-30).
                    avatar_marker = "=== Visual Identity Construction Task ==="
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
                    logger.error(f"❌ [Router] Cannot read specification template: {e}")
                    self.notifier.notify(msg.source, 'custom', {'content': f'❌ <b>[{t_agent}]</b> Specification rebuild failed: Cannot read template ({e})'})
                    continue
    
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '\x1b[200~'])
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '-l', '--', check_prompt], check=False)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', '\x1b[201~'])
                time.sleep(0.5)
                subprocess.run(['tmux', 'send-keys', '-t', f'{TMUX_SESSION_NAME}:{t_agent}', 'Enter'], check=False)
                self.notifier.notify(msg.source, 'custom', {'content': f'🔄 Sent full specification rebuild command to <b>[{t_agent}]</b>'})
            return True
        elif is_cmd(cmd_content, '/avatar_renew'):
            parts = content.split(' ', 1)
            requirement = parts[1].strip() if len(parts) > 1 else "No specific requirement"
            req_lower = requirement.lower()
            import config
            if req_lower == 'abort':  # abort is not subject to the cooldown or the "generating" restriction
                self._abort_avatar_renew(msg, target_agent)
                return True
            from_website = (msg.source == 'website')     # injected by the website: stay quiet towards the user when blocked; the outcome goes back to the website in the /inject response
            if not check_cooldown(target_agent, 'avatar_renew'):
                reply_ctx.inject_result = 'cooldown'
                if not from_website:
                    self.notifier.notify(msg.source, 'custom', {'content': f'⏳ <b>[{target_agent}]</b> Operation cooling down, please try again later.'})
                return True

            # [Command Intercept] Check if it is a history management command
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
            # Generate Token expiring in 15 minutes (a full set takes about 7-9 minutes on a slow machine; it is only verified at upload time)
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
                self.notifier.notify(msg.source, 'custom', {'content': f'🎨 Assigned <b>[{target_agent}]</b> to update Avatar...'})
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

Message from {MATRIX_USERNAME}:
Here is the current status of {target}, please analyze...
{output}

{SYS_PREFIX} Please strictly follow the [SOP] above to reply."""
                self.injector.inject(prompt, target_agent)
                _reply_watch_on_inject(target_agent, msg.source)
                self.notifier.notify(msg.source, 'custom', {'content': f'🔍 Assigned {target_agent} to inspect {target}...'})
            return True
        elif is_cmd(cmd_content, '/fix'):
            parts = content.split()
            if len(parts) > 1:
                target_name = parts[1]
                target_info = get_agent_info(target_name)
                if target_info:
                    engine = target_info.get('engine', '').lower()
                    self.notifier.notify(msg.source, 'custom', {'content': f'🚑 System initiating Hard Reset for <b>[{target_name}]</b> (engine: {engine})...'})
                    try:
                        # Create .fix_flag to activate pending message block
                        agent_dir = os.path.join(AGENT_HOME_BASE, target_name)
                        fix_flag = os.path.join(agent_dir, 'octo_cyberbrain', '.fix_flag')
                        try:
                            os.makedirs(os.path.dirname(fix_flag), exist_ok=True)
                            open(fix_flag, 'w').close()
                        except: pass

                        subprocess.run(['tmux', 'kill-window', '-t', f'{TMUX_SESSION_NAME}:{target_name}'], check=False)
                        time.sleep(1)
                        # Call setup_agent_env.py directly to rebuild the agent window
                        subprocess.Popen(['python3', os.path.join(script_dir, 'setup_agent_env.py'), '--agent', target_name])
                        self.notifier.notify(msg.source, 'custom', {'content': f'✅ <b>[{target_name}]</b> restart sequence initiated. Please wait for the agent to reconnect.'})
                    except Exception as e:
                        self.notifier.notify(msg.source, 'custom', {'content': f'❌ Failed to reset {target_name}: {e}'})
                else:
                    self.notifier.notify(msg.source, 'custom', {'content': f'❌ Cannot find Agent in config: {target_name}'})
            return True
        elif is_cmd(cmd_content, '/capture'):
            parts = content.split()
            if len(parts) > 1:
                cap_target = parts[1]
                res = subprocess.run(['tmux', 'capture-pane', '-t', f'{TMUX_SESSION_NAME}:{cap_target}', '-p'], capture_output=True, text=True)
                output = "\n".join(res.stdout.split('\n')[-50:])
                self.notifier.notify(msg.source, 'custom', {'content': f"📸 <b>[{cap_target}]</b> Screen capture:\n<code>{output}</code>"})
            return True


        # 🎙️ Automatic voice transcription: if this Agent has the octo-speech-recognizer skill installed,
        # the router runs it directly and folds the full command and the full JSON output into content,
        # which then goes through the normal conversation SOP below (the Agent no longer has to decide
        # whether to call it itself). If not installed, do nothing and keep the generic file prompt the
        # gateway already built, leaving it to the Agent (per Kenzan's 2026-11-04 decision).
        voice_acked = False
        # During GHOST reset/repair (.rotation_flag/.fix_flag) still transcribe, but skip the early acknowledgement; the result is held by the pending route below, which replies with the waiting message (same as regular files)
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
                    speech_output = (speech_res.stdout or speech_res.stderr).strip() or f'(no output, exit code {speech_res.returncode})'
                    # 辨識成功:gateway 的檔案提示(含路徑)已在指令全文中,不重複帶入,只保留使用者說明(caption)
                    voice_caption = content.split('\n\n', 1)[1] if '\n\n' in content else ''
                    content = (f"{voice_caption}\n\n" if voice_caption else "") + (
                               f"The system already ran the following command to transcribe this voice message:\n{' '.join(speech_cmd)}\n\n"
                               f"Command output (JSON):\n{speech_output}\n\n"
                               f"Use this result to handle the user's voice message; if has_speech is false, there's an error, "
                               f"or the result looks wrong, you can rerun the command above yourself (optionally with different flags, e.g. --no-tone) to check again.")
                except subprocess.TimeoutExpired:
                    # Timed out: fall back to the generic file prompt, but add a note telling the Agent to call the skill itself
                    # (not the plain generic file route).
                    content = (f"{content}\n\n"
                               f"The system tried to automatically transcribe this voice message but timed out after 30 seconds, "
                               f"so no result was obtained. Please run the following command yourself to transcribe it, then handle the user's message accordingly:\n{' '.join(speech_cmd)}")
                except Exception as e:
                    content = (f"{content}\n\n"
                               f"The system hit an error ({e}) while trying to automatically transcribe this voice message. "
                               f"Please run the following command yourself to transcribe it, then handle the user's message accordingly:\n{' '.join(speech_cmd)}")

        # 🛡️ Inject standard SOP (Matrix message processing flow)
        # ==========================================
        if msg.source in ['telegram', 'discord', 'slack', 'octo_app', 'awake'] and 'Execute the following [SOP]:' not in content:
            import config
            from config import USER_MESSAGE_SOP
            is_direct_chat = msg.source in ['telegram', 'discord', 'slack', 'octo_app']  # Awake schedules are excluded from Harness Cooldown
            if is_direct_chat and config.HARNESS_COOLDOWN_SEC > 0 and not check_cooldown(target_agent, 'harness_cooldown_user', config.HARNESS_COOLDOWN_SEC):
                final_message = f"\nMessage from {MATRIX_USERNAME}:\n{content}"
            else:
                sop = f"""{USER_MESSAGE_SOP}

Message from {MATRIX_USERNAME}:
{content}

{SYS_PREFIX} Please strictly follow the [SOP] above to reply."""
                final_message = sop
        else:
            final_message = content

        # 👻 GHOST physical file blocking and accumulation mechanism
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        flag_file = os.path.join(agent_dir, 'octo_cyberbrain', '.rotation_flag')
        fix_flag = os.path.join(agent_dir, 'octo_cyberbrain', '.fix_flag')
        pending_user_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_user.txt')

        if msg.source not in ['reaper', 'system_flush'] and (os.path.exists(flag_file) or os.path.exists(fix_flag)):
            try:
                with open(pending_user_file, 'a', encoding='utf-8') as f:
                    if os.path.exists(pending_user_file) and os.path.getsize(pending_user_file) > 0:
                        f.write("\n\n")
                    f.write(content) # Only store pure user messages
                if msg.source not in ['awake', 'reaper_idle']:
                    self.notifier.notify(msg.source, 'custom', {'content': f'🐚 <b>{target_agent}</b> is awakening the deep sea echoes, listening quietly...'})
                    sleepy_webm = os.path.join(agent_dir, 'avatar/emojis/sleepy.webm')
                    sleepy_png = os.path.join(agent_dir, 'avatar/emojis/sleepy.png')
                    sleepy_path = sleepy_webm if os.path.exists(sleepy_webm) else sleepy_png
                    if os.path.exists(sleepy_path):
                        self.notifier.notify_file(msg.source, sleepy_path, file_type='sticker')
                return True
            except Exception as e:
                logger.error(f"❌ [Router] Failed to write temporary file: {e}")

        success = self.injector.inject(final_message, target_agent, interrupt_first=(msg.source not in ['awake', 'reaper_idle', 'system_flush']))
        if success:
            _reply_watch_on_inject(target_agent, msg.source)
        if success and not voice_acked and msg.source not in ['awake', 'reaper_idle']:
            self._send_connected_ack(msg, target_agent, timestamp)

        return success

    def _send_connected_ack(self, msg, target_agent, timestamp):
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        if msg.source != 'octo_app':       # the Octo App shows its own presence and the avatar sticker below is enough; no need to say the Octo heard the call
            self.notifier.notify(msg.source, 'matrix_connected', {'timestamp': timestamp, 'agent_name': target_agent})
        
        # Automatically send Agent Avatar sticker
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
        # Octo AI Agents: liveness/description/active marker only; collaboration-team info
        # now lives in its own section below instead of being mixed into each agent's line
        agent_status_list = []
        for a in AGENTS:
            name = a['name']
            status = "🟢" if self.injector.check_session(name) else "🔴"
            active = " (⭐ Active)" if name == CURRENT_AGENT else ""
            agent_status_list.append(f"{status} <b>[{name}]</b> {a.get('description', '')}{active}")

        # 👥 Collaboration Team: its own section, grouped by team, separated from the agent descriptions above
        team_sections = []
        for grp in COLLABORATION_GROUPS:
            roles = grp.get('roles', {})
            if not roles: continue
            member_lines = [f"  • {member}: {role}" for member, role in roles.items()]
            team_sections.append(f"<b>[{grp.get('name')}]</b> {grp.get('description', '')}\n" + "\n".join(member_lines))
        team_block = "\n\n👥 <b>Collaboration Team:</b>\n" + "\n\n".join(team_sections) if team_sections else ""

        # ⏰ Awake tasks: status only shows a one-line count; the full list moved to the dedicated /awake_list command/button
        awake_count = len(self.awake.list_jobs().get('jobs', [])) if self.awake else 0
        awake_line = f"⏰ <b>Awake Tasks:</b> {awake_count} active (tap 'Awake Tasks' or send /awake_list for details)"

        channels_status = []
        try:
            tg_stat = "🟢" if subprocess.run(['curl', '-s', f'http://localhost:{TELEGRAM_GATEWAY_PORT}/health'], timeout=2).returncode == 0 else "🔴"
        except: tg_stat = "🔴"
        channels_status.append(f"• Telegram: {tg_stat}")
        channels_status.append(f"• Discord: {'🟢' if subprocess.run(['pgrep', '-f', 'discord_gateway.py']).returncode == 0 else '🔴'}")
        channels_status.append(f"• Slack: {'🟢' if subprocess.run(['pgrep', '-f', 'slack_socket_gateway.py']).returncode == 0 else '🔴'}")

        status_text = "📊 <b>OctoMatrix Status Report</b>\n\n" + \
                      "🤖 <b>Octo AI Agents:</b>\n" + "\n".join(agent_status_list) + \
                      team_block + "\n\n" + \
                      awake_line + "\n\n" + \
                      "🌐 <b>Channel Status:</b>\n" + "\n".join(channels_status)
        self.notifier.notify(msg.source, 'custom', {'content': status_text})

    def _send_awake_list(self, msg: MCMessage):
        if not self.awake:
            self.notifier.notify(msg.source, 'custom', {'content': '⏰ <b>Awake Tasks</b>\n\nThe awake system is not enabled.'})
            return

        jobs = self.awake.list_jobs().get('jobs', [])
        if not jobs:
            self.notifier.notify(msg.source, 'custom', {'content': '⏰ <b>Awake Tasks (0)</b>\n\nNo active awake tasks right now.'})
            return

        # Group by target_agent (format version B): tasks under the same Agent are clustered together,
        # easier to scan than a flat list once there are many tasks
        grouped = {}
        for j in jobs:
            grouped.setdefault(j.get('target_agent', 'Unspecified'), []).append(j)

        pieces = []
        for agent_name, agent_jobs in grouped.items():
            title = f"🐙 <b>{agent_name}</b> ({len(agent_jobs)})"
            for j in agent_jobs:
                nr = j.get('next_run_time', 'Not awoken').split('.')[0]
                schedule_text = j.get('schedule_text') or j.get('trigger', '?')
                p = j.get('prompt', 'No command')
                if len(p) > 500: p = p[:497] + "..."
                p = html.escape(p, quote=False)
                pieces.append((agent_name, title, f"  • <b>{j.get('id', '?')}</b>: {schedule_text} (next {nr})\n    └ Command: <code>{p}</code>"))

        header = f"⏰ <b>Awake Tasks ({len(jobs)})</b>\n\n"
        # Split by whole task: each message <= 3500 chars (the 3800 hard cut in the Telegram sender would split HTML tags); a task is never cut, and the agent title is reprinted on a new message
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
        import config
        help_text = config.get_help_text(CURRENT_AGENT)
        self.notifier.notify(msg.source, 'custom', {'content': help_text})

    def _send_menu(self, msg: MCMessage):
        if msg.source == 'telegram':
            kb = [[item.get('label') if isinstance(item, dict) else item for item in row] for row in CUSTOM_MENU]
            platform_kwargs = {'reply_markup': json.dumps({'keyboard': kb, 'resize_keyboard': True, 'one_time_keyboard': True})}
            self.notifier.notify(msg.source, 'custom', {'content': "📱 <b>OctoMatrix Management Menu</b>\nPlease select the function to execute:", '_platform_kwargs': platform_kwargs})
        else:
            self.notifier.notify(msg.source, 'custom', {'content': "🎮 Please send <code>/help</code> to see available commands."})

    def _agent_blocked(self, msg, target_agent):
        """The agent cannot respond during GHOST rotation / repair; commands that do not go through the pending gate (feed, play) use this to check and reply."""
        if msg.source in ['reaper', 'system_flush']:
            return False
        cyber_dir = os.path.join(AGENT_HOME_BASE, target_agent, 'octo_cyberbrain')
        return (os.path.exists(os.path.join(cyber_dir, '.rotation_flag'))
                or os.path.exists(os.path.join(cyber_dir, '.fix_flag')))

    def _reject_if_blocked(self, msg, target_agent):
        if not self._agent_blocked(msg, target_agent):
            return False
        if msg.source not in ['awake', 'reaper_idle', 'website']:
            self.notifier.notify(msg.source, 'custom', {'content': f'🐚 <b>{target_agent}</b> is waking the deep-sea echoes, listening quietly...'})
            agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
            sleepy_webm = os.path.join(agent_dir, 'avatar/emojis/sleepy.webm')
            sleepy_png = os.path.join(agent_dir, 'avatar/emojis/sleepy.png')
            sleepy_path = sleepy_webm if os.path.exists(sleepy_webm) else sleepy_png
            if os.path.exists(sleepy_path):
                self.notifier.notify_file(msg.source, sleepy_path, file_type='sticker')
        return True

    def _handle_feed(self, msg, target_agent, content):
        """Feed: validate the number -> count (avatar_state/) -> if it passes, send the item sticker to the user first -> then the normal injection SOP. (Independent of play)"""
        import config
        import feed
        if self._reject_if_blocked(msg, target_agent):
            return True
        parts = content.split(None, 1)
        item = feed.get_item(parts[1] if len(parts) > 1 else '')
        if item is None:
            self.notifier.notify(msg.source, 'custom', {'content': f'Please enter the number of the item to feed: {feed.menu_text()}'})
            return True
        item_id, item_name = item
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        item_webm = os.path.join(agent_dir, feed.item_sticker_rel(item_id))
        if not os.path.exists(item_webm):
            if _stage_generating(target_agent):
                self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_STAGE_GENERATING.format(agent=target_agent)})
                return True
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> has no feeding assets ready yet; please run <code>/avatar_renew</code> first to regenerate the avatar.'})
            return True
        if not self.injector.check_session(target_agent):
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ The window of <b>{target_agent}</b> does not exist right now, please try again later.'})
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
        """Play: validate the number -> count (avatar_state/) -> if it passes, send the item sticker to the user first -> then the normal injection SOP. (Independent of feeding)"""
        import config
        import play
        if self._reject_if_blocked(msg, target_agent):
            return True
        parts = content.split(None, 1)
        item = play.get_item(parts[1] if len(parts) > 1 else '')
        if item is None:
            self.notifier.notify(msg.source, 'custom', {'content': f'Please enter the number of the item to play with: {play.menu_text()}'})
            return True
        item_id, item_name = item
        agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
        item_webm = os.path.join(agent_dir, play.item_sticker_rel(item_id))
        if not os.path.exists(item_webm):
            if _stage_generating(target_agent):
                self.notifier.notify(msg.source, 'custom', {'content': config.AVATAR_STAGE_GENERATING.format(agent=target_agent)})
                return True
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ <b>{target_agent}</b> has no play assets ready yet; please run <code>/avatar_renew</code> first to regenerate the avatar.'})
            return True
        if not self.injector.check_session(target_agent):
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ The window of <b>{target_agent}</b> does not exist right now, please try again later.'})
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
        """Abort the reshape in progress: invalidate the Token and the resume ticket; if stage two has been entered (a ticket exists), tell the background process to terminate itself and restore the latest backup as a whole.
        If there is only a Token (the Agent has not uploaded yet), the old avatar was never touched and is not restored."""
        import glob
        import config
        COMMAND_COOLDOWNS.pop(f"{target_agent}_avatar_renew", None)  # the reshape attempt that was just blocked has taken up the cooldown; after an abort it must be possible to start over right away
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
                logger.warning(f"⚠️ [Router] Cannot write the abort flag; the background process will end by itself after its next batch upload is rejected: {e}")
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
            self.notifier.notify(msg.source, 'custom', {'content': f'📂 <b>[{target_agent}]</b> Currently has no historical avatar backups.'})
            return
            
        content_text = f"📂 <b>[{target_agent}] Historical Avatar Backups:</b>\n\n"
        for idx, path in enumerate(history_zips, 1):
            filename = os.path.basename(path)
            size_kb = os.path.getsize(path) / 1024.0
            mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S")
            content_text += f"{idx}. <code>{filename}</code> ({size_kb:.1f} KB) - {mtime}\n"
        content_text += "\n💡 Tip: Use <code>/avatar_renew restore &lt;number&gt;</code> (e.g. <code>/avatar_renew restore 1</code>) to restore.\n⏳ Extracting and sending `base.webm` or `base.png` previews in background..."
        self.notifier.notify(msg.source, 'custom', {'content': content_text})

        # Recursively extract and send preview image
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
                    caption = f"🖼️ <b>[{target_agent}] History Backup #{idx} Preview</b>\nFile: <code>{filename}</code>\nTime: {mtime}\nSize: {size_kb:.1f} KB"
                    file_type = 'sticker' if temp_preview_path.endswith('.webm') else 'photo'
                    if file_type == 'sticker':
                        self.notifier.notify_file(msg.source, temp_preview_path, file_type=file_type)
                        self.notifier.notify(msg.source, 'custom', {'content': caption})
                    else:
                        self.notifier.notify_file(msg.source, temp_preview_path, file_type=file_type, caption=caption)
            except Exception as e:
                logger.error(f"❌ [Router] Failed to extract backup #{idx} preview: {e}")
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
            self.notifier.notify(msg.source, 'custom', {'content': f'⚠️ Please specify the backup index or filename to restore, e.g., <code>/avatar_renew restore 1</code>'})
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
            self.notifier.notify(msg.source, 'custom', {'content': f'❌ Cannot find specified backup: <code>{restore_target}</code>. Use <code>/avatar_renew list</code> to see available backups.'})
            return
            
        try:
            base_png_file = os.path.join(avatar_dir, "base.png")
            base_webm_file = os.path.join(avatar_dir, "base.webm")
            if not for_abort and (os.path.exists(base_png_file) or os.path.exists(base_webm_file)):  # on abort the current state is half-done, so do not back it up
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

            if for_abort:  # on abort the backup just used is the state from before the renew; once restored the current avatar equals it, so keeping it shows a duplicate "new version" in the list and the next renew backs up the same state again, filling the 5 slots with one version and pushing out older ones; drop it, the next renew backs up again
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
                self.notifier.notify(msg.source, 'custom', {'content': f'✅ <b>[{target_agent}]</b> Avatar has been successfully restored from <code>{os.path.basename(target_zip)}</code>!'})
            
        except Exception as e:
            logger.error(f"❌ [Router] Failed to restore avatar: {e}")
            self.notifier.notify(msg.source, 'custom', {'content': f'❌ <b>[{target_agent}]</b> Failed to restore avatar: {str(e)}'})

app = Flask(__name__)
notifier = MatrixNotifier()
awake = AwakeManager()
injector = AtomicInjector(TMUX_SESSION_NAME)
handler = CommandHandler(injector, notifier, awake)

# If an agent sends no text /notify within REPLY_WATCH_SECONDS of an injection, inject one reminder and log it (no hard block, no retry).
# One Timer per agent; any injection to the agent supersedes the previous round, and only sources that require a text reply (REPLY_WATCH_SOURCES) start a new timer.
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
        # Fallback when an older notifier sends no agent_name: cancel the most recently armed agent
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
    logger.warning(f"⚠️ [Router] {agent} sent no text within {REPLY_WATCH_SECONDS}s of the last injection, reminder injected")
    try:
        handler.injector.inject(f"{SYS_PREFIX} Your last reply text was not sent via matrix_notifier.py, so the user cannot see direct output. Please answer the user's latest message or report your current status.", agent, interrupt_first=False)
    except Exception as e:
        logger.error(f"❌ [Router] Failed to inject reply reminder: {e}")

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
        ctx.setdefault('_platform_kwargs', {})['agent'] = data['agent_name']      # the App uses this to put it into the right chat room
    if data.get('platform') == 'octo_app':
        ctx.setdefault('_platform_kwargs', {})['fmt'] = 'md'                      # messages an agent sends through matrix_notifier are Markdown; router-composed ones default to a Telegram HTML subset
    success = notifier.notify(data.get('platform') or _default_platform(), data.get('template_id', 'custom'), ctx, data.get('target_id'))
    # 2026-07-31: return 502 on internal send failure instead of always 200. The body's status
    # field already flagged success/failure, and the caller (matrix_notifier.py) already checks
    # both status_code and body status, so this just makes the HTTP semantics match reality too --
    # a defensive hardening, not a behavior change for existing callers.
    if success:
        _reply_watch_text_sent(data.get('agent_name'))
    return jsonify({"status": "success" if success else "failed"}), 200 if success else 502

@app.route('/notify_file', methods=['POST'])
def notify_file_proxy():
    reply_ctx.agent = None
    p = request.form.get('platform') or _default_platform(); ft = request.form.get('file_type', 'document'); c = request.form.get('caption', ''); tid = request.form.get('target_id')
    if 'file' not in request.files: return jsonify({"status": "failed", "error": "No file"}), 400
    file = request.files['file']
    # Personal-use service, router is already bound to 127.0.0.1 — only filter
    # path-traversal-dangerous characters (/ \ control chars); keep other Unicode
    # characters (including CJK filenames) as-is. uuid prefix avoids concurrent
    # requests overwriting each other's temp file
    orig_base, orig_ext = os.path.splitext(file.filename or '')
    safe_ext = ''.join(c for c in orig_ext if c.isalnum() or c == '.')[:10]
    safe_base = ''.join(c for c in orig_base.replace('/', '_').replace('\\', '_') if ord(c) >= 32).strip().strip('.')
    safe_name = (safe_base or 'upload') + safe_ext
    temp = os.path.join('/tmp', f"{uuid.uuid4().hex}_{safe_name}")
    file.save(temp)
    try:
        success = notifier.notify_file(p, temp, ft, c, tid, display_name=safe_name, agent=request.form.get('agent_name'), fmt='md' if p == 'octo_app' else None); os.remove(temp)
        # A sticker does not count as a reply; documents, photos, videos and audio (usually with a caption) do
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
        # 🚀 Relax timeout to 60 seconds to prevent image download delays from triggering Telegram retry mechanism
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
    Receive horizontal communication requests between Agents, and physically inject into target Tmux via Injector.
    """
    data = request.get_json()
    if not data:
        return jsonify({"status": "failed", "error": "Invalid JSON"}), 400
        
    source = data.get('source')
    target_agent = data.get('target_agent')
    message = data.get('message')
    
    if not source or not target_agent or not message:
        return jsonify({"status": "failed", "error": "Missing required fields: 'source', 'target_agent', 'message'"}), 400

    # target_agent is joined into a file path; it must exactly match an agent registered in config, otherwise reject
    if target_agent not in [a['name'] for a in AGENTS]:
        return jsonify({"status": "failed", "error": "Unknown target_agent"}), 400
        
    logger.info(f"🔄 [Inter-Agent] Received horizontal communication request | Source: {source} -> Target: {target_agent}")
    
    agent_dir = os.path.join(AGENT_HOME_BASE, target_agent)
    flag_file = os.path.join(agent_dir, 'octo_cyberbrain', '.rotation_flag')
    pending_agent_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_agent.txt')

    # Encapsulate AGENT_INTERCOM_SOP (combine sender and content into full System Prompt)
    import config
    if config.HARNESS_COOLDOWN_SEC > 0 and not check_cooldown(target_agent, 'harness_cooldown_intercom', config.HARNESS_COOLDOWN_SEC):
        formatted_message = f"\nMessage from {source}:\n{message}"
    else:
        from config import get_agent_intercom_sop
        formatted_message = get_agent_intercom_sop(source, message)

    if os.path.exists(flag_file):
        try:
            with open(pending_agent_file, 'a', encoding='utf-8') as f:
                if os.path.exists(pending_agent_file) and os.path.getsize(pending_agent_file) > 0:
                    f.write("\n\n")
                f.write(formatted_message)
            logger.info(f"👻 [Inter-Agent] {target_agent} is reorganizing, message queued to pending_agent.txt")
            return jsonify({"status": "success", "message": "queued in pending_agent.txt"}), 200
        except Exception as e:
            logger.error(f"❌ [Router] Failed to write to pending_agent temporary file: {e}")

    # Call AtomicInjector for physical keystroke injection
    # Force interrupt_first=False, retaining User's absolute interrupt privilege, Agent messages can only queue
    success = handler.injector.inject(formatted_message, target_agent, interrupt_first=False)
    if success:
        _reply_watch_cancel_agent(target_agent)
    
    return jsonify({"status": "success" if success else "failed"}), 200

@app.route('/inject', methods=['POST'])
def inject():
    data = request.get_json()
    meta = data.get('metadata') or {}
    if meta.get('target_agent') is not None:           # the injection target must be a registered agent (case is normalised)
        canonical = next((a['name'] for a in AGENTS if a['name'].lower() == str(meta['target_agent']).lower()), None)
        if canonical is None:
            return jsonify({"status": "failed", "error": "unknown target_agent"}), 400
        meta['target_agent'] = canonical
    msg = MCMessage(source=data['source'], user_id=data['user_id'], username=data.get('username', 'User'), content=data['content'], metadata=meta)
    reply_ctx.inject_result = None

    # 📸 Multimedia path logging
    if 'local_path' in msg.metadata:
        logger.info(f"📸 [Router] Received multimedia message: {msg.metadata['local_path']} (Source: {msg.source})")

    try:
        success = handler.handle(msg)
        result = getattr(reply_ctx, 'inject_result', None)
    finally:
        reply_ctx.agent = None          # Flask threads are reused: do not leave it for the next request
        reply_ctx.inject_result = None
    resp = {"status": "success" if success else "failed"}
    if msg.source == 'website' and result:       # website injection: report why it was accepted or blocked (accepted/cooldown/blocked/generating); responses to other sources are unchanged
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
    """Website read-back of the look: reads only the fixed path agent_home/<name>/avatar/avatar_params.json (written by the generator from the parameters it used), validates and normalises it, no side effects."""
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
        logger.warning(f"⚠️ [Router] Failed to read avatar_params.json of {agent_name}: {e}")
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

        # agent_name is joined into a file path; it must exactly match an agent registered in config, otherwise reject
        if agent_name not in [a['name'] for a in AGENTS]:
            return jsonify({"status": "failed", "error": "Unknown agent"}), 400
            
        avatar_dir = os.path.join(AGENT_HOME_BASE, agent_name, "avatar")
        base_png_file = os.path.join(avatar_dir, "base.png")
        base_webm_file = os.path.join(avatar_dir, "base.webm")
        
        # [Mechanism Check] Check if it's "first-blood no-avatar" state
        is_first_blood = not (os.path.exists(base_png_file) or os.path.exists(base_webm_file))
        
        if is_first_blood:
            # [Exempt Pass] Bypass Token validation during First-Blood phase
            logger.info(f"✨ [Router] Agent '{agent_name}' is in First-Blood state. Bypassing Token validation.")
        else:
            # [Strict Check] Verification is required once base avatar exists
            token_data = avatar_tokens.get(agent_name)
            if not token_data or token_data["token"] != token:
                logger.warning(f"❌ [Router] Agent '{agent_name}' failed to update Avatar: Invalid or missing token.")
                return jsonify({"status": "failed", "error": "Unauthorized: Invalid or missing token"}), 401
            if datetime.now() > token_data["expires_at"]:
                logger.warning(f"❌ [Router] Agent '{agent_name}' failed to update Avatar: Token expired.")
                return jsonify({"status": "failed", "error": "Unauthorized: Token expired"}), 401
                
            # Burn Token immediately upon success
            del avatar_tokens[agent_name]
            logger.info(f"🔥 [Router] Agent '{agent_name}' Token validation passed. Token has been burned.")
            
        # [Backup old Avatar - keep 5 generations]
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
                logger.info(f"💾 [Router] Backed up old avatar to {history_zip_path}")
                
                history_zips = sorted(
                    glob.glob(os.path.join(avatar_dir, "history_*.zip")),
                    key=os.path.getmtime
                )
                while len(history_zips) > 5:
                    oldest = history_zips.pop(0)
                    os.remove(oldest)
                    logger.info(f"🗑️ [Router] Cleaning up oldest backup file: {oldest}")
            except Exception as e:
                logger.error(f"⚠️ [Router] Failed to backup old Avatar: {e}")

        # [High-Privilege Archive Unpacking] Read ZIP and extract with overwrite to avatar/ directory
        import zipfile
        import io
        zip_bytes = archive.read()
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            os.makedirs(avatar_dir, exist_ok=True)
            # Security Check: Prevent Zip Slip Vulnerability
            for member in z.namelist():
                filename = os.path.basename(member)
                if not filename:
                    continue  # Ignore directories
                # Limit extraction strictly under avatar_dir
                target_path = os.path.abspath(os.path.join(avatar_dir, member))
                if not target_path.startswith(os.path.abspath(avatar_dir)):
                    logger.warning(f"⚠️ [Router] Potential Zip Slip attack detected. Refusing to extract entry: {member}")
                    return jsonify({"status": "failed", "error": "Invalid zip entry path"}), 400
            # Stage one (only base + expressions): the old avatar's feed/play assets no longer match the new look, so clear them first (the old version was backed up above);
            # stage two rebuilds them in batches with the resume ticket; an old-version generator (whose zip still contains food/ and toy/) is unpacked as a whole as before and gets no ticket.
            import shutil
            import feed
            has_item_assets = any(m.startswith(('food/', 'toy/')) for m in z.namelist())
            if not has_item_assets:
                for layout in feed.octo_items.LAYOUT.values():
                    item_dir = os.path.join(avatar_dir, layout['dir'])
                    if os.path.isdir(item_dir):  # only clear the contents and keep the directory itself (owner and permissions set when setup_agent_env created it)
                        for name in os.listdir(item_dir):
                            path = os.path.join(item_dir, name)
                            try:
                                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                            except OSError:
                                pass
            z.extractall(avatar_dir)

        logger.info(f"✅ [Router] Agent '{agent_name}' Avatar archive unpacked and written successfully.")
        if has_item_assets:
            with avatar_stage_lock:
                avatar_stage_tickets.pop(agent_name, None)
            return jsonify({"status": "success"}), 200
        stage_ticket = _issue_stage_ticket(agent_name)  # this also invalidates the Agent's unfinished ticket from the previous round
        return jsonify({"status": "success", "stage_ticket": stage_ticket}), 200
        
    except Exception as e:
        logger.error(f"❌ [Router] Exception occurred during Avatar update: {e}")
        return jsonify({"status": "failed", "error": str(e)}), 500


def _notify_primary(text, agent_name=None):
    """A background thread (not inside the handling flow of some user message) proactively notifies the user: send to the platform of the last conversation (.last_source),
    and if it cannot be found or that platform is not enabled, fall back to an enabled channel (Telegram first, then Octo App)."""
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
    """Once ALL standalone item files of feed/play each exist and this round has not been notified yet, the router sends a system message directly to the user (not via the Agent).
    For the same item the overlay files are written first and the standalone file last, so the standalone file existing means the item is complete."""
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
    """Stage two: the background generator uploads the feed/play assets in batches with the resume ticket (only webm files under food/ and toy/ are allowed)."""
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
        # Verifying the ticket, writing the files and counting are all done under the same lock: when an abort / a new reshape round cancels the ticket, no batch lands after that
        with avatar_stage_lock:
            st = avatar_stage_tickets.get(agent_name)
            if not st or not secrets.compare_digest(st["ticket"], ticket):
                return jsonify({"status": "failed", "error": "Unauthorized: invalid ticket"}), 401
            # Overlay files are written first and standalone files last; each file is written to a temp file first and then atomically replaced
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
        logger.error(f"❌ [Router] Exception during the staged asset upload: {e}")
        return jsonify({"status": "failed", "error": str(e)}), 500


def _platform_enabled(platform):
    import config
    return bool(config.PLATFORMS_ENABLED.get(platform))


def _default_platform():
    """The channel to use when none is given: the configured default_primary_channel if enabled, otherwise an enabled one (Telegram first, then Octo App); Telegram if none."""
    import config
    primary = getattr(config, 'DEFAULT_PRIMARY_CHANNEL', 'telegram')
    for p in (primary, 'telegram', 'octo_app'):
        if _platform_enabled(p):
            return p
    return 'telegram'


def _normalize_last_source():
    """At startup, check .last_source: if the recorded channel is no longer enabled (e.g. the subscription was switched from dual channel back to a single one, which only edits the config and restarts the router),
    rewrite it to the available primary channel and drop the old channel's user_id/channel_id, otherwise matrix_notifier would use the old channel's id as the new channel's target.
    A still-valid record is left alone (a plain restart with both channels enabled must not reset the channel the user was last on)."""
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
        logger.info('[Router] .last_source channel {} is disabled, switched to {}'.format(old, target))
    except OSError:
        pass


if __name__ == '__main__':
    _normalize_last_source()
    awake.start()
    app.run(host=ROUTER_HOST, port=ROUTER_PORT)
