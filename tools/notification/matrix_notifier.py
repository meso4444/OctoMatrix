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
📢 Unified Notifier (matrix_notifier.py)
Cross-platform Notification Center - Template translation and automatic failover

Responsibilities:
1. Unified interface: notify(target_platform, template_id, context)
2. Cross-platform template rendering: Compatible with old (icon/title/content) and new (platform-specific) templates
3. Automatic failover: If main channel fails, automatically switch to backup channel
4. Multi-platform support: TG (HTML) / DS (Markdown) / SL (Plain Text)
"""

import os
import sys
import json
import re
import html
import base64
import mimetypes
import threading
import logging
from logging.handlers import RotatingFileHandler
import argparse
from typing import Dict, Any, Optional, List
from enum import Enum
from datetime import datetime

import requests
import yaml
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

# ============================================================================
# Configuration and logging
# ============================================================================

# Dynamically load project root directory into sys.path
_current_dir = os.path.dirname(os.path.abspath(__file__))
_root_dir = _current_dir
for _ in range(5):
    if os.path.exists(os.path.join(_root_dir, 'config.py')):
        if _root_dir not in sys.path:
            sys.path.insert(0, _root_dir)
        break
    _root_dir = os.path.dirname(_root_dir)

# Do not call root basicConfig: when this module is imported by the router it would configure the root
# logger first and disable the router's own log setup (octo_router.log stayed 0KB). Attach handlers to
# this module's logger only and disable propagation.
# Logs go to logs/ under the project root; fall back to /tmp if the root is not found or the dir cannot be created
_log_dir = '/tmp'
if os.path.exists(os.path.join(_root_dir, 'config.py')):
    try:
        os.makedirs(os.path.join(_root_dir, 'logs'), mode=0o750, exist_ok=True)
        _log_dir = os.path.join(_root_dir, 'logs')
    except OSError:
        pass

_log_handlers = [logging.StreamHandler()]
try:
    _log_handlers.append(RotatingFileHandler(os.path.join(_log_dir, 'matrix_notifier.log'), maxBytes=1*1024*1024, backupCount=2, encoding='utf-8'))
except PermissionError:
    # Prevent multi-user permission conflicts in container
    pass

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
logger.propagate = False
_log_fmt = logging.Formatter('[%(asctime)s] [%(levelname)s] %(message)s')
for _h in _log_handlers:
    _h.setFormatter(_log_fmt)
    logger.addHandler(_h)

# Notification service configuration
try:
    from config import MESSAGE_TEMPLATES_PATH, TELEGRAM_BOT_TOKEN
    TEMPLATES_PATH = MESSAGE_TEMPLATES_PATH
except ImportError:
    from pathlib import Path
    _cur_dir = Path(__file__).resolve().parent
    TEMPLATES_PATH = str(_cur_dir / 'message_templates.yaml')
    TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')

TELEGRAM_API_BASE_URL = "https://api.telegram.org/bot"

try:
    from config import CONFIG_PATH
except ImportError:
    from pathlib import Path
    _cur_dir = Path(__file__).resolve().parent
    CONFIG_PATH = os.getenv('CONFIG_PATH', str(_cur_dir / 'config.yaml'))
# Platform API endpoints
DISCORD_API_URL = "https://discord.com/api/v10"
SLACK_API_URL = "https://slack.com/api"


class PlatformEnum(str, Enum):
    """Communication platform enumeration"""
    TELEGRAM = 'telegram'
    DISCORD = 'discord'
    SLACK = 'slack'
    OCTO_APP = 'octo_app'
    EMAIL = 'email'


# ============================================================================
# Template management
# ============================================================================

class TemplateManager:
    """
    Message template manager
    """

    def __init__(self, templates_path: str):
        self.templates = self._load_templates(templates_path)
        logger.info(f"[Notifier] Templates loaded: {templates_path}")

    def _load_templates(self, path: str) -> dict:
        """Load message template configuration"""
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"[Notifier] Template loading failed: {e}")
            return {}

    def render(self, platform: str, template_id: str, context: Dict[str, Any]) -> str:
        """
        Render message template based on platform
        """
        software = context.get('software')
        all_templates = self.templates.get("templates", {})
        sw_templates = self.templates.get("software_templates", {})

        # 1. Prioritize software-specific templates
        template_entry = None
        if software and software in sw_templates:
            template_entry = sw_templates[software].get(template_id)
        
        # 2. Fall back to general templates
        if not template_entry:
            template_entry = all_templates.get(template_id, {})

        if not template_entry:
            return context.get('content', f"[Unknown template: {template_id}]")

        # 3. Get platform-specific content or execute Legacy merge
        template = template_entry.get(platform)
        if not template:
            # Process old icon + title + content structure
            icon = template_entry.get('icon', '')
            title = template_entry.get('title', '')
            body = template_entry.get('content', '')
            
            if icon or title or body:
                template = f"{icon} {title}\n\n{body}".strip()
            else:
                # Avoid converting entire dict to string causing format_map parsing failure
                template = f"[{template_id}] Notice: {context.get('content', '')}"
        
        # Prepare basic context
        full_context = {
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'platform': platform
        }
        full_context.update(context)

        class SafeDict(dict):
            def __missing__(self, key):
                return '{' + key + '}'

        rendered_text = str(template)
        if isinstance(template, str):
            try:
                rendered_text = template.format_map(SafeDict(full_context))
            except Exception as e:
                logger.error(f"[Notifier] Rendering exception: {e}")

        # --- Cross-platform tag automatic translation (HTML -> Markdown) ---
        if platform == 'discord':
            rendered_text = rendered_text.replace('<b>', '**').replace('</b>', '**')
            rendered_text = rendered_text.replace('<i>', '*').replace('</i>', '*')
            rendered_text = rendered_text.replace('<code>', '`').replace('</code>', '`')
            rendered_text = rendered_text.replace('<pre>', '```\n').replace('</pre>', '\n```')
        elif platform == 'slack':
            rendered_text = rendered_text.replace('<b>', '*').replace('</b>', '*')
            rendered_text = rendered_text.replace('<i>', '_').replace('</i>', '_')
            rendered_text = rendered_text.replace('<code>', '`').replace('</code>', '`')
            rendered_text = rendered_text.replace('<pre>', '```\n').replace('</pre>', '\n```')

        return rendered_text.strip()


# ============================================================================
# Platform Senders
# ============================================================================

# Which agent's message this thread is currently handling: set by the router's handle(). System replies the router composes itself
# (e.g. "assigned ...") carry no agent_name, so OctoAppSender uses this to put them into the same chat room.
reply_ctx = threading.local()


class OctoAppSender:
    """Octo App channel: hands messages to the local octo_app_gateway (127.0.0.1), which forwards them through the relay."""

    def __init__(self):
        from config import OCTO_APP_GATEWAY_PORT, OCTO_APP_STATE_DIR
        self.url = f"http://127.0.0.1:{OCTO_APP_GATEWAY_PORT}/send"
        self.token_path = os.path.join(OCTO_APP_STATE_DIR, '.local_token')

    @staticmethod
    def _plain(message: str) -> str:
        return html.unescape(re.sub(r'<[^>]+>', '', message or ''))

    @staticmethod
    def _keep(message: str, fmt: Optional[str]) -> str:
        """The App renders formatting itself (router messages are a Telegram-HTML subset, agent messages are Markdown), so keep the original text."""
        return message or ''

    FILE_MAX = 20 * 1024 * 1024   # per-file limit (the gateway sends it to the App in chunks); larger files become a text note

    def _post(self, text: str = '', agent: Optional[str] = None, file: Optional[dict] = None, fmt: Optional[str] = None) -> bool:
        try:
            with open(self.token_path, 'r') as f:
                token = f.read().strip()
            body = {'text': text, 'device_id': 'all', 'agent': agent or getattr(reply_ctx, 'agent', None), 'fmt': fmt or 'html'}
            if file:
                body['file'] = file
            resp = requests.post(self.url, json=body, headers={'X-Local-Token': token}, timeout=60 if file else 10)
            return resp.status_code == 200
        except Exception as e:
            logger.error(f"[Notifier] Octo App send failed: {type(e).__name__}")
            return False

    def send(self, target_id: str, message: str, agent: Optional[str] = None, fmt: Optional[str] = None, **kwargs) -> bool:
        text = self._keep(message, fmt)
        chunks = [text[i:i+3800] for i in range(0, len(text), 3800)] or ['']
        return all(self._post(c, agent, fmt=fmt) for c in chunks if c)

    def send_file(self, target_id: str, file_path: str, file_type: str = 'document', caption: str = '', display_name: Optional[str] = None,
                  agent: Optional[str] = None, fmt: Optional[str] = None, **kwargs) -> bool:
        name = display_name or os.path.basename(file_path)
        try:
            size = os.path.getsize(file_path)
            if size > self.FILE_MAX:
                note = f"📎 {name} (the {size // (1024 * 1024)} MB file exceeds the App's {self.FILE_MAX // (1024 * 1024)} MB per-file limit)"
                if caption:
                    note += "\n" + self._plain(caption)
                return self._post(note, agent, fmt='md')
            with open(file_path, 'rb') as f:
                raw = f.read()
        except Exception as e:
            logger.error(f"[Notifier] Octo App failed to read the file: {type(e).__name__}")
            return False
        mime = mimetypes.guess_type(name)[0] or ('video/webm' if file_path.lower().endswith('.webm') else 'application/octet-stream')
        return self._post('', agent, file={'name': name, 'mime': mime, 'kind': file_type, 'caption': self._keep(caption, fmt),
                                           'data': base64.b64encode(raw).decode()}, fmt=fmt)


class TelegramSender:
    def __init__(self, bot_token: str):
        self.api_url = f"https://api.telegram.org/bot{bot_token}"

    def send(self, chat_id: str, message: str, parse_mode: str = 'HTML', **kwargs) -> bool:
        try:
            chunks = [message[i:i+3800] for i in range(0, len(message), 3800)]
            success = True
            for chunk in chunks:
                data = {'chat_id': chat_id, 'text': chunk, 'parse_mode': parse_mode}
                # Telegram exclusive keyboard support
                if 'reply_markup' in kwargs: data["reply_markup"] = kwargs["reply_markup"]
                resp = requests.post(f"{self.api_url}/sendMessage", json=data, timeout=5)
                if resp.status_code != 200:
                    if parse_mode:
                        logger.warning(f"[Notifier] Telegram parsing error ({resp.status_code}), attempting to resend in plain text mode. Error: {resp.text}")
                        if 'parse_mode' in data:
                            del data['parse_mode']
                        resp = requests.post(f"{self.api_url}/sendMessage", json=data, timeout=5)
                        if resp.status_code != 200:
                            logger.error(f"[Notifier] Telegram plain text resend failed: {resp.text}")
                            success = False
                    else:
                        logger.error(f"[Notifier] Telegram send failed: {resp.text}")
                        success = False
            return success
        except: return False

    def send_file(self, chat_id: str, file_path: str, file_type: str = 'document', caption: str = '', **kwargs) -> bool:
        is_temp_webp = False
        target_path = file_path
        try:
            # Sticker special processing: auto convert to WebP and force no caption
            if file_type == 'sticker':
                if file_path.lower().endswith('.webm'):
                    pass  # WebM dynamic stickers are natively supported, no conversion needed
                elif not file_path.lower().endswith('.webp'):
                    try:
                        from PIL import Image
                        target_path = file_path + ".webp"
                        Image.open(file_path).save(target_path, "WEBP")
                        is_temp_webp = True
                    except Exception as e:
                        logger.warning(f"[Notifier] Sticker conversion failed: {e}. Falling back to original.")
                        target_path = file_path  # Restore path if conversion fails
                caption = "" # Stickers force no text

            method_map = {'photo': 'sendPhoto', 'video': 'sendVideo', 'audio': 'sendAudio', 'sticker': 'sendSticker'}
            method = method_map.get(file_type, 'sendDocument')
            
            param_map = {'photo': 'photo', 'video': 'video', 'audio': 'audio', 'sticker': 'sticker'}
            param = param_map.get(file_type, 'document')
            
            # Auto-detect photo and if gif, change to sendAnimation
            if file_type == 'photo' and target_path.lower().endswith('.gif'):
                method = 'sendAnimation'
                param = 'animation'
            
            # display_name: the filename the end user should see. Callers (e.g. /notify_file's
            # temp file) may have prefixed the on-disk filename with a uuid for local needs
            # (avoiding concurrent-request collisions); always prefer display_name over
            # target_path's basename so that internal implementation details don't leak out
            display_name = kwargs.get('display_name') or os.path.basename(target_path)
            with open(target_path, 'rb') as f:
                data = {'chat_id': chat_id, 'parse_mode': 'HTML'}
                if caption:
                    data['caption'] = caption[:1000]
                resp = requests.post(f"{self.api_url}/{method}", files={param: (display_name, f)}, data=data, timeout=30)
                # Truncating the caption to 1000 chars, or stray <, > characters in it, can cut off
                # or misfire an HTML tag, causing a Telegram 400. send() already retries as plain
                # text; add the same fallback here (2026-07-31).
                if resp.status_code != 200 and 'parse_mode' in data:
                    logger.warning(f"[Notifier] Telegram file caption parse error ({resp.status_code}), retrying as plain text. Error: {resp.text}")
                    del data['parse_mode']
                    f.seek(0)
                    resp = requests.post(f"{self.api_url}/{method}", files={param: (display_name, f)}, data=data, timeout=30)
                    if resp.status_code != 200:
                        logger.error(f"[Notifier] Telegram plain-text file retry failed: {resp.text}")
                return resp.status_code == 200
        except Exception as e:
            logger.error(f"[Notifier] Telegram failed to send file: {e}")
            return False
        finally:
            if is_temp_webp and os.path.exists(target_path):
                try: os.remove(target_path)
                except: pass


class DiscordSender:
    def __init__(self, bot_token: str):
        self.headers = {'Authorization': f'Bot {bot_token}'}

    def send(self, channel_id: str, message: str, **kwargs) -> bool:
        try:
            chunks = [message[i:i+1900] for i in range(0, len(message), 1900)]
            success = True
            for chunk in chunks:
                resp = requests.post(f"{DISCORD_API_URL}/channels/{channel_id}/messages", json={'content': chunk}, headers=self.headers, timeout=5)
                if resp.status_code not in [200, 201]: success = False
            return success
        except: return False

    def send_file(self, channel_id: str, file_path: str, file_type: str = 'document', caption: str = '', **kwargs) -> bool:
        is_temp_webp = False
        target_path = file_path
        try:
            if file_type == 'sticker':
                if file_path.lower().endswith('.webm'):
                    pass  # WebM dynamic stickers are natively supported, no conversion needed
                elif not file_path.lower().endswith('.webp'):
                    try:
                        from PIL import Image
                        target_path = file_path + ".webp"
                        Image.open(file_path).save(target_path, "WEBP")
                        is_temp_webp = True
                    except Exception as e:
                        logger.warning(f"[Notifier] Sticker conversion failed: {e}. Falling back to original.")
                        target_path = file_path  # Restore path if conversion fails
                caption = "" # Sticker mode has no text

            display_name = kwargs.get('display_name') or os.path.basename(target_path)
            with open(target_path, 'rb') as f:
                data = {'content': caption[:1900]}
                resp = requests.post(f"{DISCORD_API_URL}/channels/{channel_id}/messages", files={'file': (display_name, f)}, data=data, headers=self.headers, timeout=30)
                return resp.status_code in [200, 201]
        except: return False
        finally:
            if is_temp_webp and os.path.exists(target_path):
                try: os.remove(target_path)
                except: pass


class SlackSender:
    def __init__(self, bot_token: str):
        self.bot_token = bot_token
        self.client = WebClient(token=bot_token)
        self.headers = {'Authorization': f'Bearer {bot_token}'}

    def send(self, channel_id: str, message: str, **kwargs) -> bool:
        try:
            chunks = [message[i:i+3800] for i in range(0, len(message), 3800)]
            success = True
            for chunk in chunks:
                resp = self.client.chat_postMessage(channel=channel_id, text=chunk)
                if not resp.get('ok'):
                    logger.error(f"[Notifier] Slack send failed: {resp.get('error')}")
                    success = False
            return success
        except SlackApiError as e:
            logger.error(f"[Notifier] Slack API exception: {e.response['error']}")
            return False
        except Exception as e:
            logger.error(f"[Notifier] Slack send unknown exception: {e}")
            return False

    def send_file(self, channel_id: str, file_path: str, file_type: str = 'document', caption: str = '', **kwargs) -> bool:
        is_temp_webp = False
        target_path = file_path
        try:
            if file_type == 'sticker':
                if file_path.lower().endswith('.webm'):
                    pass  # WebM dynamic stickers are natively supported, no conversion needed
                elif not file_path.lower().endswith('.webp'):
                    try:
                        from PIL import Image
                        target_path = file_path + ".webp"
                        Image.open(file_path).save(target_path, "WEBP")
                        is_temp_webp = True
                    except Exception as e:
                        logger.warning(f"[Notifier] Sticker conversion failed: {e}. Falling back to original.")
                        target_path = file_path  # Restore path if conversion fails
                caption = "" # Sticker mode has no text

            display_name = kwargs.get('display_name') or os.path.basename(target_path)
            # Use files_upload_v2 to automatically handle the new 3-stage upload process (2025+ spec)
            resp = self.client.files_upload_v2(
                channel=channel_id,
                file=target_path,
                filename=display_name,
                initial_comment=caption[:1900] if caption else None,
                title=display_name
            )
            return resp.get('ok', False)
        except Exception as e:
            logger.error(f"[Notifier] Slack file send exception: {e}")
            return False
        finally:
            if is_temp_webp and os.path.exists(target_path):
                try: os.remove(target_path)
                except: pass


# ============================================================================
# Unified notifier
# ============================================================================

class MatrixNotifier:
    def __init__(self, config_path: str = CONFIG_PATH, templates_path: str = TEMPLATES_PATH):
        self.template_manager = TemplateManager(templates_path)
        self.senders = self._initialize_senders()

    def _initialize_senders(self) -> Dict[str, Any]:
        senders = {}
        tg = os.getenv('TELEGRAM_BOT_TOKEN')
        if tg: senders['telegram'] = TelegramSender(tg)
        ds = os.getenv('DISCORD_TOKEN')
        if ds: senders['discord'] = DiscordSender(ds)
        sl = os.getenv('SLACK_BOT_TOKEN')
        if sl: senders['slack'] = SlackSender(sl)
        try:
            from config import PLATFORMS_ENABLED
            if PLATFORMS_ENABLED.get('octo_app'): senders['octo_app'] = OctoAppSender()
        except Exception as e:
            logger.error(f"[Notifier] Failed to initialise the Octo App sender: {e}")
        return senders

    def _get_target_id(self, platform):
        from config import TELEGRAM_CHAT_ID, DISCORD_CHANNEL_ID, SLACK_CHANNEL_ID
        env_id = os.environ.get(f"{platform.upper()}_CHAT_ID") or os.environ.get(f"{platform.upper()}_CHANNEL_ID")
        if env_id: return env_id
        return {'telegram': TELEGRAM_CHAT_ID, 'discord': DISCORD_CHANNEL_ID, 'slack': SLACK_CHANNEL_ID, 'octo_app': 'all'}.get(platform)

    def notify(self, target_platform: str, template_id: str, context: Dict[str, Any], target_id: Optional[str] = None) -> bool:
        # Check if platform is enabled
        try:
            from config import PLATFORMS_ENABLED
            if not PLATFORMS_ENABLED.get(target_platform, True):
                logger.warning(f"[Notifier] Platform {target_platform} is disabled, skipping notification")
                return False
        except ImportError:
            pass

        message = self.template_manager.render(target_platform, template_id, context)
        sender = self.senders.get(target_platform)
        if not sender: return False
        if not target_id: target_id = self._get_target_id(target_platform)
        if not target_id: return False
        
        # Pass all platform-specific parameters
        return sender.send(target_id, message, **context.get('_platform_kwargs', {}))

    def notify_file(self, target_platform: str, file_path: str, file_type: str = 'document', caption: str = '', target_id: Optional[str] = None, display_name: Optional[str] = None, agent: Optional[str] = None, fmt: Optional[str] = None) -> bool:
        # Check if platform is enabled
        try:
            from config import PLATFORMS_ENABLED
            if not PLATFORMS_ENABLED.get(target_platform, True):
                logger.warning(f"[Notifier] Platform {target_platform} is disabled, skipping file send")
                return False
        except ImportError:
            pass

        sender = self.senders.get(target_platform)
        if not sender: return False
        if not target_id: target_id = self._get_target_id(target_platform)
        if not target_id: return False
        
        return sender.send_file(target_id, file_path, file_type, caption, display_name=display_name, agent=agent, fmt=fmt)


def get_router_url() -> str:
    curr = os.path.dirname(os.path.abspath(__file__))
    for _ in range(4):
        port_file = os.path.join(curr, '.router_port')
        if os.path.exists(port_file):
            try:
                with open(port_file, 'r') as f:
                    p = f.read().strip()
                    if p: return f"http://localhost:{p}"
            except: pass
        curr = os.path.dirname(curr)
    return f"http://localhost:{os.getenv('ROUTER_PORT', 12210)}"

def get_agent_name():
    # Same logic as agent_intercom's get_source_agent: env var first, else walk up to octo_cyberbrain/.cyberbrain_env;
    # returns None if not found (agent_name is optional on the router side; older notifiers or unknown names fall back
    # to the most recently armed agent)
    name = os.getenv("AGENT_NAME")
    if name: return name
    curr = os.path.dirname(os.path.abspath(__file__))
    for _ in range(4):
        env_file = os.path.join(curr, 'octo_cyberbrain', '.cyberbrain_env')
        if os.path.exists(env_file):
            try:
                with open(env_file, 'r') as f:
                    for line in f:
                        if line.startswith("AGENT_NAME="):
                            return line.strip().split('=', 1)[1] or None
            except Exception: pass
        curr = os.path.dirname(curr)
    return None

def _core_root():
    """專案根目錄 = 放 octo_router.py 的那層。.last_source 只由 Router 寫在這裡,
    不採信往上途中更近處的同名檔(例如 agent 自己放進 toolbox 的覆寫檔)。"""
    curr = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        if os.path.exists(os.path.join(curr, 'octo_router.py')):
            return curr
        curr = os.path.dirname(curr)
    return None

def get_source_info():
    enabled_platforms = {}
    default_platform = 'telegram'
    
    # Attempt to get default main channel and enabled status from config
    try:
        from config import DEFAULT_PRIMARY_CHANNEL, PLATFORMS_ENABLED
        default_platform = DEFAULT_PRIMARY_CHANNEL
        enabled_platforms = PLATFORMS_ENABLED
        
        # If default channel is disabled, auto select first enabled channel
        if not enabled_platforms.get(default_platform, False):
            active = [k for k, v in enabled_platforms.items() if v]
            if active: default_platform = active[0]
    except ImportError:
        pass

    root = _core_root()
    path = os.path.join(root, '.last_source') if root else None
    if path and os.path.exists(path):
        try:
            import json
            with open(path, 'r') as f:
                source = json.load(f)
                p = source.get('platform')
                # 如果來源平台被禁用，強制降級到預設平台
                if enabled_platforms and p and not enabled_platforms.get(p, False):
                    source['platform'] = default_platform
                return source
        except: pass
    return {'platform': default_platform}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='OctoMatrix Matrix Notifier CLI (Multi-Channel)')
    parser.add_argument('message', nargs='*', help='Message content')
    parser.add_argument('--file', nargs=2, metavar=('TYPE', 'PATH'), help='Send a file (type: photo, video, audio, document, sticker)')
    parser.add_argument('--caption', help='Caption for the file')
    parser.add_argument('--template', default='custom', help='Template ID to use')
    parser.add_argument('--software', help='Software name for template lookup')
    parser.add_argument('--keyboard', help='JSON string for TG custom keyboard')
    parser.add_argument('--get-id', action='store_true', help='Helper to find Telegram Chat ID')
    
    # Intercept sys.argv to safely handle dash-prefixed messages
    import sys
    known_flags = {'--file': 2, '--caption': 1, '--template': 1, '--software': 1, '--keyboard': 1, '--get-id': 0, '-h': 0, '--help': 0}
    new_argv = []
    i = 1
    while i < len(sys.argv):
        arg = sys.argv[i]
        if arg in known_flags:
            new_argv.append(arg)
            n = known_flags[arg]
            for _ in range(n):
                i += 1
                if i < len(sys.argv):
                    new_argv.append(sys.argv[i])
        else:
            new_argv.append('--')
            new_argv.extend(sys.argv[i:])
            break
        i += 1

    args = parser.parse_args(new_argv)

    if args.get_id:
        if not TELEGRAM_BOT_TOKEN: print("❌ Missing TELEGRAM_BOT_TOKEN"); sys.exit(1)
        resp = requests.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates").json()
        if resp.get('result'):
            print(f"✅ Latest Chat ID: {resp['result'][-1]['message']['chat']['id']}")
        else:
            print("⚠️ No updates found. Send a message to your bot first.")
        sys.exit(0)

    source = get_source_info()
    platform = source.get('platform', 'telegram')
    
    target_id = source.get('channel_id')
    if not target_id and platform == 'telegram': target_id = source.get('user_id')

    context = {'software': args.software} if args.software else {}
    if args.keyboard:
        # Only Telegram supports this parameter
        try: context['_platform_kwargs'] = {'reply_markup': json.loads(args.keyboard)}
        except: print("❌ Invalid keyboard JSON")

    router_url = get_router_url()

    if args.file:
        f_type, f_path = args.file
        caption = (args.caption or " ".join(args.message)).replace('\\n', '\n')
        if platform == 'telegram':
            # Telegram parse_mode=HTML treats literal <, >, & as markup. CLI callers (an agent typing
            # or pasting a code snippet) never intend real tags, so escaping unconditionally avoids code
            # snippets triggering a 400 (2026-07-31: octocodex hit this 14 times in a short window).
            # Only escape for Telegram, so Discord/Slack don't show literal &lt; entities. Router-internal
            # calls to notifier.notify() (which deliberately use <b>/<code>) never go through here.
            caption = html.escape(caption, quote=False)
        if not os.path.exists(f_path): print(f"❌ File not found: {f_path}"); sys.exit(1)
        try:
            with open(f_path, 'rb') as f:
                # [Optimization] Send only when target_id is valid to avoid passing invalid strings
                payload = {'platform': platform, 'file_type': f_type, 'caption': caption}
                if get_agent_name(): payload['agent_name'] = get_agent_name()
                if target_id and str(target_id).lower() not in ['none', 'null', 'undefined']:
                    payload['target_id'] = target_id
                    
                resp = requests.post(f"{router_url}/notify_file", files={'file': (os.path.basename(f.name), f)}, data=payload, timeout=30)
                # Router always returns HTTP 200 for /notify_file; the real success/failure is in the
                # JSON body's status field. Checking status_code alone falsely reports success when the
                # actual Telegram send failed (reported by a user on 2026-07-24).
                try: body_status = resp.json().get("status")
                except Exception: body_status = None
                if resp.status_code == 200 and body_status == "success": print(f"✅ File sent via Router to {platform}"); sys.exit(0)
                else: print(f"❌ Router reported delivery failure: {resp.text}"); sys.exit(1)
        except Exception as e: print(f"❌ Error: {e}"); sys.exit(1)

    elif args.message or args.template != 'custom':
        msg_content = " ".join(args.message).replace('\\n', '\n')
        if platform == 'telegram':
            # Same as above: only escape CLI-typed text and only for Telegram; router-internal system
            # messages and Discord/Slack are unaffected.
            msg_content = html.escape(msg_content, quote=False)
        context['content'] = msg_content
        payload = {'platform': platform, 'template_id': args.template, 'context': context, 'target_id': target_id}
        if get_agent_name(): payload['agent_name'] = get_agent_name()
        try:
            resp = requests.post(f"{router_url}/notify", json=payload, timeout=10)
            # Same as above: /notify also always returns HTTP 200, so the JSON body's status field
            # must be checked separately.
            try: body_status = resp.json().get("status")
            except Exception: body_status = None
            if resp.status_code == 200 and body_status == "success": print(f"✅ Message sent via Router to {platform}"); sys.exit(0)
            else: print(f"❌ Router reported delivery failure: {resp.text}"); sys.exit(1)
        except Exception as e: print(f"❌ Error: {e}"); sys.exit(1)
    else:
        parser.print_help()
