#!/usr/bin/env python3
"""
Octo App Gateway (PoC v0) - VM 端的 Octo App 通道。

- 對中繼(relay)建立「VM 主動外連」的 WebSocket，VM 本身不開任何對外入口。
- App 裝置身份由本程式驗證(裝置金鑰 ECDSA P-256 challenge/response)，不信任中繼。
- 收到 App 訊息 -> POST router /inject (source='octo_app')；router 回覆 -> 本機 API /send -> 中繼 -> App。
- 離線補送：每個方向各自用序號(seq)，收到才 ack，重連後依序號補送，重複的丟棄。
- 管理指令(配對/撤銷)只開在 127.0.0.1，且需 X-Local-Token(只有系統帳號讀得到)，由 router 的 /app_* 指令呼叫，
  router 只接受 Telegram 來源的這些指令(App 不能自己核准自己)。

PoC 範圍：訊框在 TLS 內為明文(尚未加 Noise)，只用測試訊息。協定細節見 octo-app-poc/spec/PROTOCOL.md。
設定檔(含註冊權杖，必須只有執行本程式的帳號讀得到，建議 0600)：OCTO_APP_CONFIG，預設 /etc/octo-app/config.json
  {"relay_url": "wss://<relay-host>", "vm_id": "<vm id>", "enroll_token": "<token>"}
"""
import asyncio
import base64
import hashlib
import hmac
import html
import io
import json
import logging
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler

import aiohttp
from aiohttp import web
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(script_dir)
import config
import octo_app_noise as noise
from octo_app_history import History
from octo_app_outq import OutQueue

CONFIG_PATH = config.OCTO_APP_CONFIG_PATH
STATE_DIR = config.OCTO_APP_STATE_DIR
LOCAL_PORT = config.OCTO_APP_GATEWAY_PORT
INJECT_URL = config.ROUTER_INJECT_ENDPOINT
NOTIFY_URL = INJECT_URL.rsplit('/', 1)[0] + '/notify'

E2E_PROLOGUE = b'octo-app-v1|'
TOKEN_MAX = 512
TOKEN_PREFIX = 'octo1.'
HS_TTL = 30                    # 握手從第一則到第三則的秒數上限
HS_MAX_PENDING = 16            # 同時進行中的握手上限(擋住灌爆記憶體)
INNER_MAX = noise.MAX_MESSAGE - noise.TAG_LEN   # 加密通道內單一訊框(JSON 位元組)上限
RELAY_PING_SEC = int(os.environ.get('OCTO_APP_RELAY_PING_SEC', '60'))   # 每隔幾秒送一個要由中繼物件(Durable Object)本身回 pong 的應用層 ping;協定層 heartbeat 會被邊緣代答,邊緣活著不代表中繼物件活著
RELAY_PONG_SEC = int(os.environ.get('OCTO_APP_RELAY_PONG_SEC', '15'))   # ping 送出後幾秒沒收到 pong,就判定這條中繼連線半死,關掉重連
HB_SEC = int(os.environ.get('OCTO_APP_HB_SEC', '60'))   # 每隔幾秒對每條已握手的手機連線送一個加密心跳(手機 10 分鐘沒收到就知道這台 VM 沒在服務)
PAIR_TTL = 300                 # 配對碼有效秒數
PAIR_MAX_WRONG = 3             # 同一配對碼最多猜錯次數
PAIR_PENDING_TTL = 300         # 等待使用者核准的秒數
CHALLENGE_TTL = 30
TEXT_MAX = 4000
OUTQ_MAX = 2500                # 每裝置離線佇列訊框數上限(超過丟最舊)
OUTQ_MAX_BYTES = 64 * 1024 * 1024
OUTQ_TTL = 86400               # 離線佇列存活秒數
CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # 去掉易混淆字元
CODE_LEN = 10

AGENT_HOME_BASE = os.environ.get('OCTO_AGENT_HOME') or os.path.join(script_dir, 'agent_home')
FILE_RAW_MAX = 36 * 1024          # 單一訊框可帶的檔案大小(貼圖與頭像約 7KB)，超過的由 notifier 端改成文字通知
AVATAR_PX = 96
DOWN_CHUNK = 24 * 1024            # VM->App 檔案分塊(原始位元組)
UP_CHUNK_MAX = 32 * 1024          # App->VM 單一分塊上限
FILE_MAX = 20 * 1024 * 1024       # 單檔上限(雙向),與 Telegram 對齊
FILE_MAX_CHUNKS = 1024            # 上傳分塊數上限(20MB / App 每塊 24KB ≈ 854)
DOWN_PACE_SEC = 0.01              # 下傳檔案時每個訊框間隔,避免超過中繼對 VM 連線的速率桶(200/s)而被靜默丟棄
UP_KINDS = {'photo': 'image', 'document': 'file', 'audio': 'audio', 'voice': 'voice', 'video': 'video'}
FID_RE = re.compile(r'^[0-9a-f]{32}$')
PUSH_TOKEN_RE = re.compile(r'^[A-Za-z0-9_:\-\.]{20,4096}$')
UP_STALE_SEC = 3600

LOG_DIR = os.environ.get('OCTO_LOG_DIR') or os.path.join(script_dir, 'logs')
try:
    os.makedirs(LOG_DIR, mode=0o750, exist_ok=True)
except Exception:
    LOG_DIR = '/tmp'
logging.basicConfig(
    level=logging.INFO, format='[%(asctime)s] [%(levelname)s] [OctoApp] %(message)s',
    handlers=[RotatingFileHandler(os.path.join(LOG_DIR, 'octo_app_gateway.log'), maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8'),
              logging.StreamHandler()])
log = logging.getLogger('octo-app-gw')   # 不記訊息內容、不記權杖


def b64d(s):
    return base64.b64decode(s + '=' * (-len(s) % 4), validate=False)


def b64e(b):
    return base64.b64encode(b).decode()


def token_checksum(payload_b64: str) -> str:
    return hashlib.sha256(payload_b64.encode()).hexdigest()[:4]


def parse_app_token(tok: str) -> dict:
    """octo1.<base64url(JSON)>.<4 字元檢查碼>。回傳 {room, pub(32 bytes), psk(32 bytes), relay}；格式不符丟 ValueError。"""
    if not isinstance(tok, str) or not (0 < len(tok) <= TOKEN_MAX) or not re.fullmatch(r'[A-Za-z0-9_.\-]+', tok):
        raise ValueError('bad token')
    if not tok.startswith(TOKEN_PREFIX):
        raise ValueError('bad token')
    parts = tok[len(TOKEN_PREFIX):].split('.')
    if len(parts) != 2 or not hmac.compare_digest(parts[1].encode(), token_checksum(parts[0]).encode()):
        raise ValueError('bad token')
    try:
        j = json.loads(base64.urlsafe_b64decode(parts[0] + '=' * (-len(parts[0]) % 4)))
        pub, psk = base64.b64decode(j['pub'], validate=True), base64.b64decode(j['psk'], validate=True)
        room, relay = j['room'], j['relay']
    except Exception:
        raise ValueError('bad token')
    if j.get('v') != 1 or not isinstance(room, str) or not re.fullmatch(r'[0-9a-f]{32}', room) or len(pub) != 32 or len(psk) != 32 \
            or not isinstance(relay, str) or not relay.startswith(('wss://', 'ws://')):
        raise ValueError('bad token')
    return {'room': room, 'pub': pub, 'psk': psk, 'relay': relay}


def vm_name():
    """這台 VM 的名稱(App 用來顯示與分辨訂閱)：Docker 的 INSTANCE_NAME，沒有就用主機名稱。"""
    return (os.environ.get('INSTANCE_NAME') or socket.gethostname() or '')[:60]


def known_agents():
    return [a for a in getattr(config, 'AGENTS', []) if a.get('name')]


def online_windows():
    """VM 上目前有 tmux 視窗的奧可托；查不到回傳 None(App 顯示未知)。"""
    try:
        out = subprocess.run(['tmux', 'list-windows', '-t', config.TMUX_SESSION_NAME, '-F', '#{window_name}'],
                             capture_output=True, text=True, timeout=3)
        return set(out.stdout.split()) if out.returncode == 0 else None
    except Exception:
        return None


_avatar_cache = {}


def avatar_thumb(name):
    """頭像縮圖(PNG 96px)的 base64，沒有或失敗回 None。名稱來自設定檔(受信任)。"""
    path = os.path.join(AGENT_HOME_BASE, name, 'avatar', 'base.png')
    try:
        mtime = os.path.getmtime(path)
        c = _avatar_cache.get(name)
        if c and c[0] == mtime:
            return c[1]
        from PIL import Image
        im = Image.open(path).convert('RGBA')
        im.thumbnail((AVATAR_PX, AVATAR_PX))
        buf = io.BytesIO()
        im.save(buf, 'PNG', optimize=True)
        data = buf.getvalue()
        b = b64e(data) if len(data) <= FILE_RAW_MAX else None
        _avatar_cache[name] = (mtime, b)
        return b
    except Exception:
        return None


def avatar_media(name):
    """頭像：優先動畫版 base.webm(約 7KB，VP9)，沒有、不是 webm 或超過單一訊框上限時退回 base.png 縮圖。回傳 (mime, base64)，都沒有回 (None, None)。"""
    path = os.path.join(AGENT_HOME_BASE, name, 'avatar', 'base.webm')
    try:
        st = os.stat(path)
        if 0 < st.st_size <= FILE_RAW_MAX:
            key = (st.st_mtime, st.st_size)
            c = _avatar_cache.get(name + ':webm')
            if c and c[0] == key:
                return 'video/webm', c[1]
            with open(path, 'rb') as fh:
                raw = fh.read(FILE_RAW_MAX + 1)
            if raw[:4] == b'\x1aE\xdf\xa3':                 # EBML header: a real webm, not some other file the path happens to point at
                b = b64e(raw)
                _avatar_cache[name + ':webm'] = (key, b)
                return 'video/webm', b
    except OSError:
        pass
    th = avatar_thumb(name)
    return ('image/png', th) if th else (None, None)


def safe_filename(name, kind):
    """只留 basename 與安全字元；沒有副檔名時依類型補。"""
    base = os.path.basename(str(name or '')).replace('\x00', '')
    stem, ext = os.path.splitext(base)
    ext = re.sub(r'[^A-Za-z0-9.]', '', ext)[:10]
    stem = re.sub(r'[^\w\-. ]', '_', stem, flags=re.UNICODE).strip('. ')[:60] or 'file'
    if not ext:
        ext = {'photo': '.jpg', 'voice': '.webm', 'audio': '.webm', 'video': '.mp4'}.get(kind, '')
    return stem + ext


def upload_prompt(kind, path, caption):
    """與 telegram_gateway.py 對應的檔案提示，讓 agent 與 router 的行為跟 Telegram 版相同。"""
    P = getattr(config, 'SYS_PREFIX', '')
    head = {'photo': 'Please process this image', 'document': 'Please process this file', 'audio': 'Please process this audio file',
            'voice': 'Please process this voice message', 'video': 'Please process this video file'}[kind]
    prompt = f"{P}{head}, file path: `{path}`"
    if caption:
        prompt += f"\n\nUser explanation/question:\n{caption}"
    elif kind == 'photo':
        prompt += "\nTasks:\n1. Describe image content.\n2. Extract text (if any).\n3. Summarize key points."
    return prompt


def push_preview(text=None, kind=None, name=None):
    """推播預覽(純文字、最多 120 字)。注意:預覽會經過推播服務商,之後做端到端加密時改成只叫醒。"""
    if text is not None:
        t = re.sub(r'<[^>]+>', '', text)
        t = re.sub(r'[*_`#>~]', '', t)
        t = re.sub(r'\s+', ' ', t).strip()
        return t[:120] or 'New message'
    label = {'sticker': '[Sticker]', 'photo': '[Image]', 'voice': '[Voice]', 'audio': '[Audio]', 'video': '[Video]', 'animation': '[Animation]'}.get(kind)
    return label or ('[File] ' + str(name or '')[:60])


ENV_KEYS = (('OCTO_APP_RELAY_URL', 'relay_url'), ('OCTO_APP_VM_ID', 'vm_id'),
            ('OCTO_APP_ENROLL_TOKEN', 'enroll_token'), ('OCTO_APP_TOKEN', 'app_token'))


def load_config():
    """設定來源:環境變數(core 目錄 .env 載入,與 Telegram bot token 同一處)優先,config.json 次之(可以不存在)。
    有 app_token 時,沒給的 vm_id 與 relay_url 取 token 內的 room 與 relay。"""
    c = {}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            c = json.load(f)
    for env_key, field in ENV_KEYS:
        if os.environ.get(env_key):
            c[field] = os.environ[env_key].strip()
    if c.get('app_token'):
        try:
            t = parse_app_token(c['app_token'])
        except ValueError:
            raise SystemExit('invalid app_token format')
        c.setdefault('vm_id', t['room'])
        c.setdefault('relay_url', t['relay'])
    for k in ('relay_url', 'vm_id', 'enroll_token'):
        if not c.get(k):
            raise SystemExit(f'missing config field: {k} (env OCTO_APP_* or {CONFIG_PATH})')
    return c


class Devices:
    """已配對裝置白名單(只存公鑰)，檔案 0600。"""

    def __init__(self):
        os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
        os.chmod(STATE_DIR, 0o700)
        self.path = os.path.join(STATE_DIR, 'devices.json')
        self.data = {}
        if os.path.exists(self.path):
            with open(self.path, 'r', encoding='utf-8') as f:
                self.data = json.load(f)

    def save(self):
        tmp = self.path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def add(self, device_id, name, pub_b64):
        self.data[device_id] = {'name': name, 'pub': pub_b64, 'created': int(time.time()), 'last_seen': 0, 'c_seq': 0, 's_seq': 0}
        self.save()

    def remove(self, device_id):
        if self.data.pop(device_id, None) is not None:
            self.save()
            return True
        return False


def device_id_from_pub(pub_raw: bytes) -> str:
    return hashlib.sha256(pub_raw).hexdigest()[:16]


def sas_for(code: str, pub_raw: bytes, vm_id: str) -> str:
    h = hashlib.sha256(b'octo-sas-v1|' + code.encode() + b'|' + pub_raw + b'|' + vm_id.encode()).hexdigest()
    return f'{int(h[:12], 16) % 1000000:06d}'


def verify_sig(pub_raw: bytes, message: bytes, sig_raw: bytes) -> bool:
    """WebCrypto ECDSA 簽章為 raw r||s(64 bytes)，轉成 DER 驗證。"""
    try:
        if len(sig_raw) != 64:
            return False
        r, s = int.from_bytes(sig_raw[:32], 'big'), int.from_bytes(sig_raw[32:], 'big')
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_raw)
        pub.verify(encode_dss_signature(r, s), message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


class Gateway:
    def __init__(self, cfg):
        self.cfg = cfg
        self.vm_id = cfg['vm_id']
        self.devices = Devices()
        try:
            self.history = History(os.path.join(STATE_DIR, 'history.db'))
        except Exception as e:                      # 歷史功能不可用時只失去歷史，不影響收發
            log.error('history store unavailable: %s', type(e).__name__)
            self.history = None
        self.relay_ws = None
        self.conns = {}               # relay cid -> device_id (已驗證)
        self.pending_auth = {}        # cid -> (device_id, nonce, expires)
        self.pairing = None           # {'code', 'expires', 'wrong'}
        self.pending_pair = {}        # sas -> {'cid','device_id','name','pub','expires'}
        try:
            self.outq = OutQueue(os.path.join(STATE_DIR, 'outq.db'), OUTQ_MAX, OUTQ_MAX_BYTES, OUTQ_TTL)
        except Exception as e:                      # 佇列不可用時只失去離線補送，不影響即時收發
            log.error('offline queue unavailable: %s', type(e).__name__)
            self.outq = None
        self.dev_locks = {}                         # device_id -> Lock：補送與即時送出不交錯
        self.locks = {}
        self.session = None
        self.local_token = self._load_local_token()
        self.hs = {}                  # cid -> (Handshake, 過期時間)：進行中的 Noise 握手
        self.ping_wait = None         # 已送出、還在等中繼回 pong 的 ping 時間
        self.ping_last = time.time()
        self.sessions = {}            # cid -> {'send','recv','lock'}：握手完成的加密通道
        self.e2e = False
        tok = cfg.get('app_token') or ''
        if tok:
            self._e2e_setup(tok.strip())

    # ------------------------------------------------------------ e2e (Noise) setup
    def _e2e_setup(self, tok):
        """app_token 存在 = E2E 模式：只收 Noise 加密訊框；token 有誤就拒絕啟動，不退回明文。"""
        try:
            t = parse_app_token(tok)
        except ValueError:
            raise SystemExit('invalid app_token format')
        if t['room'] != self.vm_id:
            raise SystemExit('app_token room does not match vm_id')
        self.tok = t
        if t['relay'].rstrip('/') != self.cfg['relay_url'].rstrip('/'):
            log.warning('token relay != gateway relay_url: the App connects to the token relay (%s) but this gateway connects to %s; they must be the same relay',
                        t['relay'], self.cfg['relay_url'])
        self.static_priv = self._load_static_key()
        self.token_fp = hashlib.sha256(tok.encode()).hexdigest()
        self.dev_id = device_id_from_pub(t['pub'])
        stale = [d for d, v in self.devices.data.items() if v.get('token_fp') != self.token_fp]
        for d in stale:                                       # token 換了(指紋不同)＝覆蓋：丟棄舊 App 公鑰、舊裝置與舊離線佇列
            self.devices.data.pop(d)
            if self.outq is not None:
                self.outq.drop_device(d)
        if stale:
            self.devices.save()
            log.info('app_token changed: dropped %d old device(s)', len(stale))
        if self.dev_id not in self.devices.data:
            self.devices.add(self.dev_id, 'Octo App', b64e(t['pub']))
            self.devices.data[self.dev_id]['token_fp'] = self.token_fp
            self.devices.save()
        self.e2e = True
        log.info('E2E mode on (Noise XXpsk3), device=%s', self.dev_id)

    def _load_static_key(self):
        path = os.path.join(STATE_DIR, 'noise_static.key')
        if not os.path.exists(path):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(noise.generate_private().hex())
        with open(path, 'r') as f:
            return bytes.fromhex(f.read().strip())

    # ------------------------------------------------------------ helpers
    def _load_local_token(self):
        path = os.path.join(STATE_DIR, '.local_token')
        if not os.path.exists(path):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(secrets.token_hex(32))
        with open(path, 'r') as f:
            return f.read().strip()

    async def relay_send(self, env):
        ws = self.relay_ws
        if ws is None or ws.closed:
            return False
        try:
            await ws.send_str(json.dumps(env, separators=(',', ':')))
            return True
        except Exception:
            return False

    async def reply(self, cid, frame):
        """送訊框給某連線。E2E 模式且該連線已完成握手時加密；沒握手完成的連線只會收到明文的 nh/auth_ok/nack。"""
        sess = self.sessions.get(cid)
        if sess is None:
            return await self.relay_send({'c': cid, 'f': frame})
        pt = json.dumps(frame, separators=(',', ':'), ensure_ascii=False).encode()
        if len(pt) > INNER_MAX:
            log.warning('frame too large for e2e (%d bytes) type=%s', len(pt), frame.get('t'))
            return False
        async with sess['lock']:                               # 加密與送出不可交錯：Noise nonce 嚴格遞增，接收端依序解密
            if self.sessions.get(cid) is not sess:
                return False
            try:
                ct = sess['send'].encrypt(pt)
            except noise.NoiseError:
                self._drop_session(cid)
                return False
            return await self.relay_send({'c': cid, 'f': {'t': 'ne', 'd': b64e(ct)}})

    def _drop_session(self, cid):
        self.sessions.pop(cid, None)
        self.conns.pop(cid, None)
        self.hs.pop(cid, None)

    async def record(self, **kw):
        """寫一則聊天歷史，回傳 hid；失敗只記 log，不影響收發。"""
        if self.history is None:
            return None
        try:
            return await asyncio.to_thread(self.history.add, **kw)
        except Exception as e:
            log.warning('history write failed: %s', type(e).__name__)
            return None

    async def notify_owner(self, text):
        """走 router /notify 以 Telegram 通知用戶(信任管道)。"""
        try:
            async with self.session.post(NOTIFY_URL, json={'platform': 'telegram', 'template_id': 'custom', 'context': {'content': text}},
                                         timeout=aiohttp.ClientTimeout(total=15)) as r:
                return r.status == 200
        except Exception as e:
            log.warning('notify_owner failed: %s', type(e).__name__)
            return False

    # ------------------------------------------------------------ frames from app (via relay)
    async def handle_envelope(self, env):
        if env.get('t') == 'pong':                       # 中繼物件回的應用層 pong:這條連線是活的
            self.ping_wait = None
            return
        pr = env.get('push_result')
        if isinstance(pr, dict):                          # 中繼回報推播結果：代碼失效就清掉
            dev = self.devices.data.get(str(pr.get('device', '')))
            if dev and pr.get('status') == 'unregistered' and dev.pop('push', None):
                self.devices.save()
                log.info('push token dropped (unregistered) device=%s', pr.get('device'))
            return
        cid, f = env.get('c'), env.get('f')
        if not isinstance(cid, str) or not isinstance(f, dict):
            return
        if self.e2e:
            await self.handle_e2e(cid, f)
        else:
            await self.dispatch(cid, f)

    async def handle_e2e(self, cid, f):
        """E2E 模式：只認握手(nh)與加密訊框(ne)；其餘明文訊框(除 ping)一律拒絕。"""
        t = f.get('t')
        if t == 'nh':
            await self.on_nh(cid, f)
        elif t == 'ne':
            await self.on_ne(cid, f)
        elif t != 'ping':
            await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'e2e_required'}})

    async def on_nh(self, cid, f):
        i = f.get('i')
        try:
            msg = b64d(f['d'])
            if i == 1:
                self._drop_session(cid)                         # 同一連線重新握手：舊通道作廢
                now = time.time()
                for c in [c for c, (_, exp) in self.hs.items() if now > exp]:
                    del self.hs[c]
                if len(self.hs) >= HS_MAX_PENDING:
                    await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'busy'}})
                    return
                hs = noise.Handshake(False, self.static_priv, self.tok['psk'], E2E_PROLOGUE + self.vm_id.encode())
                hs.read_message(msg)
                out = hs.write_message(b'')
                self.hs[cid] = (hs, now + HS_TTL)
                await self.relay_send({'c': cid, 'f': {'t': 'nh', 'i': 2, 'd': b64e(out)}})
            elif i == 3:
                entry = self.hs.pop(cid, None)
                if not entry or time.time() > entry[1]:
                    raise noise.NoiseError('no handshake')
                hs = entry[0]
                payload = hs.read_message(msg)
                if not hs.done or not hmac.compare_digest(hs.remote_static, self.tok['pub']):
                    raise noise.NoiseError('unexpected static key')
                dev = self.devices.data.get(self.dev_id)
                if not dev:
                    await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'revoked'}})
                    return
                try:
                    name = str(json.loads(payload).get('name', ''))[:40] if payload else ''
                except Exception:
                    name = ''
                if name:
                    dev['name'] = name
                dev['last_seen'] = int(time.time())
                self.devices.save()
                await self.relay_send({'c': cid, 'f': {'t': 'auth_ok', 'device_id': self.dev_id}})   # 明文：中繼靠它標記該連線已驗證
                self.sessions[cid] = {'send': hs.send, 'recv': hs.recv, 'lock': asyncio.Lock()}
                self.conns[cid] = self.dev_id
                log.info('e2e session up device=%s', self.dev_id)
                await self.reply(cid, {'t': 'auth_ok', 'device_id': self.dev_id, 'last_c_seq': dev['c_seq'], 'vm_name': vm_name()})
                await self.resend_queue(cid, self.dev_id)
            else:
                raise noise.NoiseError('bad step')
        except (noise.NoiseError, KeyError, ValueError, TypeError):
            self.hs.pop(cid, None)
            log.warning('e2e handshake failed')
            await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'bad_handshake'}})

    async def on_ne(self, cid, f):
        sess = self.sessions.get(cid)
        if sess is None:
            await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'not_authed'}})
            return
        try:
            inner = json.loads(sess['recv'].decrypt(b64d(f['d'])))
            if not isinstance(inner, dict):
                raise ValueError('not an object')
        except (noise.NoiseError, KeyError, ValueError, TypeError):
            self._drop_session(cid)                             # 解密失敗：nonce 已對不上，通道作廢，由 App 重連重新握手
            log.warning('e2e decrypt failed, session dropped')
            await self.relay_send({'c': cid, 'f': {'t': 'nack', 'reason': 'session_reset'}})
            return
        if inner.get('t') in ('hello', 'auth', 'pair', 'nh', 'ne'):
            return
        await self.dispatch(cid, inner)

    async def dispatch(self, cid, f):
        t = f.get('t')
        if t == 'hello':
            await self.on_hello(cid, f)
        elif t == 'auth':
            await self.on_auth(cid, f)
        elif t == 'pair':
            await self.on_pair(cid, f)
        elif t == 'ack':
            await self.on_ack(cid, f)
        elif t == 'msg':
            await self.on_msg(cid, f)
        elif t == 'up':
            await self.on_up(cid, f)
        elif t == 'push_token':
            await self.on_push_token(cid, f)
        elif t == 'hist_req':
            await self.on_hist(cid, f)
        elif t in ('agents', 'menu'):
            if cid not in self.conns:
                await self.reply(cid, {'t': 'nack', 'reason': 'not_authed'})
            elif t == 'agents':
                await self.on_agents(cid, f)
            else:
                await self.on_menu(cid)

    async def on_ack(self, cid, f):
        """手機確認收到 s_seq<=seq 的訊框：從離線佇列刪除(重複與亂序的 ack 無害)。"""
        dev_id, seq = self.conns.get(cid), f.get('seq')
        if dev_id is None or self.outq is None or not isinstance(seq, int) or isinstance(seq, bool):
            return
        try:
            await asyncio.to_thread(self.outq.ack, dev_id, seq)
        except Exception as e:
            log.warning('queue ack failed: %s', type(e).__name__)

    async def on_hello(self, cid, f):
        dev_id = str(f.get('device_id', ''))
        if dev_id not in self.devices.data:
            await self.reply(cid, {'t': 'auth_fail', 'reason': 'unknown_device'})
            return
        nonce = secrets.token_bytes(32)
        self.pending_auth[cid] = (dev_id, nonce, time.time() + CHALLENGE_TTL)
        await self.reply(cid, {'t': 'challenge', 'nonce': b64e(nonce)})

    async def on_auth(self, cid, f):
        entry = self.pending_auth.pop(cid, None)          # 一次性：每個 nonce 只能用一次
        if not entry or time.time() > entry[2]:
            await self.reply(cid, {'t': 'auth_fail', 'reason': 'no_challenge'})
            return
        dev_id, nonce, _ = entry
        dev = self.devices.data.get(dev_id)
        try:
            sig = b64d(str(f.get('sig', '')))
        except Exception:
            sig = b''
        if not dev or not verify_sig(b64d(dev['pub']), b'octo-app-auth-v1|' + self.vm_id.encode() + b'|' + nonce, sig):
            log.warning('auth failed device=%s', dev_id)
            await self.reply(cid, {'t': 'auth_fail', 'reason': 'bad_signature'})
            return
        self.conns[cid] = dev_id
        dev['last_seen'] = int(time.time())
        self.devices.save()
        log.info('device authed id=%s', dev_id)
        await self.reply(cid, {'t': 'auth_ok', 'device_id': dev_id, 'last_c_seq': dev['c_seq']})
        await self.resend_queue(cid, dev_id)

    async def on_pair(self, cid, f):
        p = self.pairing
        if not p or time.time() > p['expires']:
            self.pairing = None
            await self.reply(cid, {'t': 'pair_denied', 'reason': 'no_active_pairing'})
            return
        code = str(f.get('code', '')).strip().upper()
        if not hmac.compare_digest(code.encode(), p['code'].encode()):
            p['wrong'] += 1
            log.warning('pair wrong code (%d/%d)', p['wrong'], PAIR_MAX_WRONG)
            if p['wrong'] >= PAIR_MAX_WRONG:
                self.pairing = None
                await self.notify_owner('⚠️ The pairing code was guessed wrong 3 times and is void. If this was not you, someone may be trying to pair.')
            await self.reply(cid, {'t': 'pair_denied', 'reason': 'bad_code'})
            return
        try:
            pub_raw = b64d(str(f.get('pub', '')))
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_raw)
        except Exception:
            await self.reply(cid, {'t': 'pair_denied', 'reason': 'bad_key'})
            return
        name = str(f.get('name', 'device'))[:40]
        self.pairing = None                                 # 配對碼單次使用
        sas = sas_for(code, pub_raw, self.vm_id)
        self.pending_pair = {sas: {'cid': cid, 'device_id': device_id_from_pub(pub_raw), 'name': name, 'pub': b64e(pub_raw),
                                   'expires': time.time() + PAIR_PENDING_TTL}}
        await self.reply(cid, {'t': 'pair_pending', 'sas': sas})
        await self.notify_owner(f'🔐 A new device requests pairing: {html.escape(name)}\nConfirmation code: {sas}\n'
                                f'The App shows the same code; if both match, reply /app_approve {sas} to approve; if this is not you, reply /app_cancel. Valid for 5 minutes.')

    def _hist_query(self, room, f):
        """依模式查歷史，回傳要併進回覆的欄位。mb/ma = 這批結果之前/之後還有沒有(App 據此決定能不能繼續往前/往後滑)。"""
        mode = f.get('mode')
        h = self.history
        if mode == 'around':                       # 跳轉落點(關鍵字結果被點、或日期的第一則)：前後各一頁
            items, mb, ma = h.around(room, f.get('hid'))
            return {'mode': mode, 'items': items, 'mb': mb, 'ma': ma}
        items, more = h.page(room, mode, before_hid=f.get('before_hid'), after_hid=f.get('after_hid') or 0,
                             day=f.get('day'), tz_minutes=f.get('tz') or 0, limit=f.get('limit') or 50, kw=f.get('kw'))
        out = {'mode': mode, 'items': items, 'more': more}
        if mode == 'day':                          # 一天翻完後，前後的日子還有訊息就繼續給 App 滑
            out['mb'] = bool(items) and h.has_before(room, items[0]['hid'])
            out['ma'] = bool(items) and (more or h.has_after(room, items[-1]['hid']))
        elif mode == 'after':
            out['ma'] = more
        elif mode == 'before':
            out['mb'] = more
        return out

    async def on_hist(self, cid, f):
        """聊天歷史查詢(只有已驗證的裝置)：mode='before' 往更早翻頁，mode='day' 取當地某一天。"""
        rid = str(f.get('id', ''))[:64]
        if cid not in self.conns:
            await self.reply(cid, {'t': 'nack', 'reason': 'not_authed', 'id': rid})
            return
        out = {'t': 'hist', 'id': rid, 'room': str(f.get('room', ''))[:60]}
        room = out['room']
        if self.history is None:
            out['error'] = 'unavailable'
        elif room != '_system' and not any(a['name'] == room for a in known_agents()):
            out['error'] = 'bad_room'
        else:
            try:
                out.update(await asyncio.to_thread(self._hist_query, room, f))
            except (ValueError, TypeError):
                out['error'] = 'bad_request'
            except Exception as e:
                log.warning('history read failed: %s', type(e).__name__)
                out['error'] = 'unavailable'
        await self.reply(cid, out)

    async def on_agents(self, cid, f):
        """聊天室清單：奧可托名單(含簡介、是否在線、頭像雜湊)；頭像只送 App 還沒有或已更新的。"""
        online = online_windows()
        have = f.get('have') if isinstance(f.get('have'), dict) else {}
        agents, avatars = [], []
        for a in known_agents():
            mime, th = avatar_media(a['name'])
            av = hashlib.sha1((mime + th).encode()).hexdigest()[:8] if th else None
            agents.append({'name': a['name'], 'description': str(a.get('description', ''))[:120],
                           'online': None if online is None else a['name'] in online, 'av': av})
            if th and have.get(a['name']) != av:
                avatars.append((a['name'], mime, th, av))
        await self.reply(cid, {'t': 'agents', 'agents': agents, 'default': getattr(config, 'DEFAULT_ACTIVE_AGENT', '')})
        for name, mime, th, av in avatars:
            await self.reply(cid, {'t': 'avatar', 'agent': name, 'mime': mime, 'data': th, 'av': av})

    async def on_menu(self, cid):
        """選單：沿用 Telegram 版 config 的選單(去掉「喚醒某奧可托」切換項，App 用聊天室取代)。"""
        items = []
        row_no = 0
        for row in getattr(config, 'CUSTOM_MENU', []):
            row_items = []
            for it in row:
                if isinstance(it, dict) and it.get('command') and not str(it['command']).startswith('/switch'):
                    row_items.append({'label': str(it.get('label', ''))[:30], 'command': str(it['command'])[:200],
                                      'prompt': str(it.get('prompt', ''))[:1500], 'row': row_no})
            if row_items:                                  # 沿用 Telegram 鍵盤的列分組(整列都是 /switch 的列不留空列)
                items.extend(row_items)
                row_no += 1
        await self.reply(cid, {'t': 'menu', 'items': items})

    async def on_msg(self, cid, f):
        dev_id = self.conns.get(cid)
        if not dev_id:
            await self.reply(cid, {'t': 'nack', 'reason': 'not_authed', 'id': f.get('id')})
            return
        seq, text = f.get('seq'), f.get('text')
        if not isinstance(seq, int) or not isinstance(text, str) or not text or len(text) > TEXT_MAX:
            await self.reply(cid, {'t': 'nack', 'reason': 'bad_frame', 'id': f.get('id')})
            return
        lock = self.locks.setdefault(dev_id, asyncio.Lock())
        async with lock:
            dev = self.devices.data.get(dev_id)
            if not dev:
                await self.reply(cid, {'t': 'nack', 'reason': 'revoked', 'id': f.get('id')})
                return
            if seq <= dev['c_seq']:                       # 重複：已處理過，只回 ack
                await self.reply(cid, {'t': 'ack', 'seq': dev['c_seq']})
                return
            if seq != dev['c_seq'] + 1:                   # 跳號：要求從 expected 起依序重送
                await self.reply(cid, {'t': 'nack', 'reason': 'gap', 'expected': dev['c_seq'] + 1})
                return
            meta = {}
            agent = f.get('agent')
            if agent is not None:                          # 聊天室對應的奧可托：每則訊息自帶 target_agent，不改全域切換狀態
                canonical = next((a['name'] for a in known_agents() if a['name'] == agent), None)
                if canonical is None:
                    # 不能因為一則無效訊息卡死序號：照常消耗序號並 ack，再回一則系統提示
                    dev['c_seq'] = seq
                    self.devices.save()
                    await self.reply(cid, {'t': 'ack', 'seq': seq})
                    await self.send_to_devices('⚠️ That agent was not found; the message was not sent.', dev_id)
                    return
                meta['target_agent'] = canonical
            payload = {'source': 'octo_app', 'user_id': dev_id, 'username': dev['name'], 'content': text, 'metadata': meta}
            try:
                async with self.session.post(INJECT_URL, json=payload, timeout=aiohttp.ClientTimeout(total=20)) as r:
                    ok = (r.status == 200 and (await r.json()).get('status') == 'success')
            except Exception as e:
                log.warning('inject failed: %s', type(e).__name__)
                ok = False
            if not ok:
                await self.reply(cid, {'t': 'nack', 'reason': 'router_error', 'id': f.get('id')})
                return
            hid = await self.record(room=meta.get('target_agent') or getattr(config, 'DEFAULT_ACTIVE_AGENT', '') or '_system',
                                    direction='out', kind='text', text=text, device=dev_id)
            dev['c_seq'] = seq
            dev['last_seen'] = int(time.time())
            self.devices.save()
            await self.reply(cid, {'t': 'ack', 'seq': seq, **({'hid': hid} if hid else {})})

    # ------------------------------------------------------------ server -> device
    async def on_push_token(self, cid, f):
        dev_id = self.conns.get(cid)
        tok = f.get('token')
        if not dev_id or not isinstance(tok, str) or not PUSH_TOKEN_RE.match(tok):
            return
        dev = self.devices.data.get(dev_id)
        if dev and dev.get('push') != tok:
            dev['push'] = tok
            self.devices.save()

    def _up_dir(self, dev_id):
        d = os.path.join(STATE_DIR, 'uploads', dev_id)
        os.makedirs(d, mode=0o700, exist_ok=True)
        return d

    def _cleanup_uploads(self):
        root = os.path.join(STATE_DIR, 'uploads')
        if not os.path.isdir(root):
            return
        now = time.time()
        for dev in os.listdir(root):
            d = os.path.join(root, dev)
            for fn in os.listdir(d):
                p = os.path.join(d, fn)
                try:
                    if now - os.path.getmtime(p) > UP_STALE_SEC:
                        os.remove(p)
                except OSError:
                    pass

    def _store_chunk(self, dev_id, f):
        """寫入一個上傳分塊。回傳 ('bad', None) / ('ok', None) / ('final', info)。最後一塊只寫檔,不推進 next,成功注入後才由呼叫端清理。"""
        fid, idx, n = str(f.get('fid', '')), f.get('idx'), f.get('n')
        if not FID_RE.match(fid) or not isinstance(idx, int) or not isinstance(n, int) or not (0 <= idx < n <= FILE_MAX_CHUNKS):
            return 'bad', None
        try:
            data = b64d(str(f.get('data', '')))
        except Exception:
            return 'bad', None
        if not data or len(data) > UP_CHUNK_MAX:
            return 'bad', None
        d = self._up_dir(dev_id)
        meta_p, part_p = os.path.join(d, fid + '.json'), os.path.join(d, fid + '.part')
        if idx == 0:
            kind, size = f.get('kind'), f.get('size')
            agent = f.get('agent')
            if kind not in UP_KINDS or not isinstance(size, int) or not (0 < size <= FILE_MAX) or n < -(-size // UP_CHUNK_MAX):
                return 'bad', None
            if agent is not None and not any(a['name'] == agent for a in known_agents()):
                return 'bad', None
            meta = {'kind': kind, 'size': size, 'n': n, 'agent': agent, 'name': safe_filename(f.get('name'), kind),
                    'caption': str(f.get('caption', ''))[:1000], 'next': 0, 'got': 0, 'final_written': False}
            open(part_p, 'wb').close()
        else:
            try:
                with open(meta_p, 'r', encoding='utf-8') as fh:
                    meta = json.load(fh)
            except Exception:
                return 'bad', None
            if meta.get('n') != n:
                return 'bad', None
        is_final = idx == n - 1
        if meta.get('final_written') and is_final:          # 最後一塊已寫入,上次注入失敗,這次只重試注入
            return 'final', meta
        if idx != meta['next'] or meta['got'] + len(data) > meta['size']:
            return 'bad', None
        with open(part_p, 'ab') as fh:
            fh.write(data)
        meta['got'] += len(data)
        if is_final:
            if meta['got'] != meta['size']:
                return 'bad', None
            meta['final_written'] = True
        else:
            meta['next'] += 1
        tmp = meta_p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(meta, fh)
        os.replace(tmp, meta_p)
        return ('final' if is_final else 'ok'), meta

    async def _deliver_upload(self, dev_id, dev, fid, meta):
        """檔案收齊:放進該奧可托的 downloads_temp(與 Telegram 版相同位置與權限),組提示後交給 router。"""
        agent = meta.get('agent') or getattr(config, 'DEFAULT_ACTIVE_AGENT', '')
        d = self._up_dir(dev_id)
        meta_p, part_p = os.path.join(d, fid + '.json'), os.path.join(d, fid + '.part')
        dest_dir = os.path.join(AGENT_HOME_BASE, agent, 'downloads_temp')
        stem, ext = os.path.splitext(meta['name'])
        dest = os.path.join(dest_dir, f"{time.strftime('%Y%m%d_%H%M%S')}_{fid[:8]}{ext}")
        if not os.path.exists(dest):
            os.makedirs(dest_dir, exist_ok=True)
            shutil.copyfile(part_p, dest)
            os.chmod(dest, 0o666)
        payload = {'source': 'octo_app', 'user_id': dev_id, 'username': dev['name'],
                   'content': upload_prompt(meta['kind'], dest, meta['caption']),
                   'metadata': {'file_type': UP_KINDS[meta['kind']], 'local_path': dest, 'target_agent': agent}}
        try:
            async with self.session.post(INJECT_URL, json=payload, timeout=aiohttp.ClientTimeout(total=90)) as r:   # 語音會先在 router 內辨識
                ok = (r.status == 200 and (await r.json()).get('status') == 'success')
        except Exception as e:
            log.warning('inject (upload) failed: %s', type(e).__name__)
            ok = False
        hid = None
        if ok:
            for p in (meta_p, part_p):
                try:
                    os.remove(p)
                except OSError:
                    pass
            log.info('upload delivered kind=%s size=%d', meta['kind'], meta['size'])
            hid = await self.record(room=agent, direction='out', kind=meta['kind'], text=meta['caption'], fname=meta['name'],
                                    size=meta['size'], device=dev_id)
        return ok, hid

    async def on_up(self, cid, f):
        dev_id = self.conns.get(cid)
        if not dev_id:
            await self.reply(cid, {'t': 'nack', 'reason': 'not_authed', 'id': f.get('id')})
            return
        seq = f.get('seq')
        if not isinstance(seq, int):
            await self.reply(cid, {'t': 'nack', 'reason': 'bad_frame', 'id': f.get('id')})
            return
        lock = self.locks.setdefault(dev_id, asyncio.Lock())
        async with lock:
            dev = self.devices.data.get(dev_id)
            if not dev:
                await self.reply(cid, {'t': 'nack', 'reason': 'revoked', 'id': f.get('id')})
                return
            if seq <= dev['c_seq']:
                await self.reply(cid, {'t': 'ack', 'seq': dev['c_seq']})
                return
            if seq != dev['c_seq'] + 1:
                await self.reply(cid, {'t': 'nack', 'reason': 'gap', 'expected': dev['c_seq'] + 1})
                return
            status, meta = self._store_chunk(dev_id, f)
            if status == 'bad':
                # 壞掉的上傳不能卡死序號:消耗序號、ack,並回一則系統提示(App 會把該檔標為失敗)
                dev['c_seq'] = seq
                self.devices.save()
                await self.reply(cid, {'t': 'ack', 'seq': seq})
                await self.reply(cid, {'t': 'up_fail', 'fid': str(f.get('fid', ''))[:40]})
                return
            hid = None
            if status == 'final':
                ok, hid = await self._deliver_upload(dev_id, dev, str(f['fid']), meta)
                if not ok:
                    await self.reply(cid, {'t': 'nack', 'reason': 'router_error', 'id': f.get('id')})
                    return
            dev['c_seq'] = seq
            dev['last_seen'] = int(time.time())
            self.devices.save()
            await self.reply(cid, {'t': 'ack', 'seq': seq, **({'hid': hid} if hid else {})})

    async def send_to_devices(self, text, device_id=None, agent=None, file=None, fmt=None):
        targets = [device_id] if device_id else list(self.devices.data.keys())
        sent = 0
        hid = None
        if file or text:                                   # 歷史只記一次(不是每個裝置一筆)，檔案與貼圖只記中繼資料
            hid = await self.record(room=agent or '_system', direction='in', kind=(file['kind'] if file else 'text'),
                                    text=(file['caption'] if file else text), fmt=((file.get('fmt') if file else fmt) or None),
                                    fname=(file['name'] if file else None), mime=(file['mime'] if file else None),
                                    size=(len(b64d(file['data'])) if file else None))
        for d in targets:
            dev = self.devices.data.get(d)
            if not dev:
                continue
            raw = b64d(file['data']) if file else None
            n = max(1, -(-len(raw) // DOWN_CHUNK)) if file else 1
            fid = uuid.uuid4().hex
            for idx in range(n):
                dev['s_seq'] += 1
                if file:
                    chunk = raw[idx * DOWN_CHUNK:(idx + 1) * DOWN_CHUNK]
                    frame = {'t': 'file', 'seq': dev['s_seq'], 'id': uuid.uuid4().hex, 'fid': fid, 'idx': idx, 'n': n,
                             'data': b64e(chunk), 'ts': int(time.time())}
                    if idx == 0:
                        frame.update({'kind': file['kind'], 'name': file['name'], 'mime': file['mime'], 'size': len(raw),
                                      'caption': file['caption']})
                        if hid:
                            frame['hid'] = hid
                        if file.get('fmt'):
                            frame['fmt'] = file['fmt']
                else:
                    frame = {'t': 'msg', 'seq': dev['s_seq'], 'id': uuid.uuid4().hex, 'text': text, 'ts': int(time.time())}
                    if hid:
                        frame['hid'] = hid
                    if fmt in ('html', 'md'):
                        frame['fmt'] = fmt
                if agent:
                    frame['agent'] = agent
                env = {'to_device': d, 'f': frame}
                if idx == 0 and dev.get('push'):               # 每則訊息只在第一個訊框附推播提示;中繼只在裝置沒有連線時才發
                    env['push'] = {'token': dev['push'], 'title': agent or 'Octo', 'agent': agent or '',
                                   'body': push_preview(text) if not file else push_preview(kind=file['kind'], name=file['name'])}
                    if self.e2e:                                # 推播會經過推播服務商，E2E 模式只叫醒、不帶內容
                        env['push']['body'] = 'New message'
                if self.outq is not None:                      # 先寫入 VM 離線佇列再送出;手機 ack 後才刪
                    try:
                        await asyncio.to_thread(self.outq.add, d, frame['seq'], frame)
                    except Exception as e:
                        log.warning('queue write failed: %s', type(e).__name__)
                async with self._dev_lock(d):
                    if self.e2e:                               # 加密是每條連線一把金鑰，不能用 to_device 廣播；沒有連線時只送推播(不帶訊框)
                        live = [c for c, dv in self.conns.items() if dv == d]
                        for c in live:
                            await self.reply(c, frame)
                        if 'push' in env:                      # 沒有連線:只送推播。有連線:仍附上有條件的推播(cond),由中繼依手機的前景/背景與活性決定要不要推——被滑掉或凍結的手機連線,VM 這邊看不出來
                            await self.relay_send({'to_device': d, 'push': env['push'], **({'cond': True} if live else {})})
                    else:
                        await self.relay_send(env)
                if file:
                    await asyncio.sleep(DOWN_PACE_SEC)
            sent += 1
        if sent:
            self.devices.save()
        return sent

    def _dev_lock(self, dev_id):
        return self.dev_locks.setdefault(dev_id, asyncio.Lock())

    async def resend_queue(self, cid, dev_id):
        """裝置驗證成功後，依序補送它尚未 ack 的訊框(手機依 seq 去重)。"""
        if self.outq is None:
            return
        try:
            frames = await asyncio.to_thread(self.outq.pending, dev_id)
        except Exception as e:
            log.warning('queue read failed: %s', type(e).__name__)
            return
        async with self._dev_lock(dev_id):
            for fr in frames:
                if self.conns.get(cid) != dev_id or not await self.reply(cid, fr):
                    return
                if fr.get('t') == 'file':
                    await asyncio.sleep(DOWN_PACE_SEC)

    # ------------------------------------------------------------ local admin API (127.0.0.1 only)
    def _auth(self, request):
        return hmac.compare_digest(request.headers.get('X-Local-Token', '').encode(), self.local_token.encode())

    async def api_send(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        d = await request.json()
        text = str(d.get('text', ''))
        file = d.get('file') if isinstance(d.get('file'), dict) else None
        if file:
            try:
                raw_len = len(b64d(str(file.get('data', ''))))
            except Exception:
                raw_len = FILE_MAX + 1
            if raw_len > FILE_MAX or raw_len == 0:
                return web.json_response({'status': 'failed', 'error': 'file_too_large'}, status=413)
            file = {'kind': str(file.get('kind', 'document'))[:16], 'name': str(file.get('name', 'file'))[:80], 'mime': str(file.get('mime', ''))[:60],
                    'caption': str(file.get('caption', ''))[:500], 'data': str(file['data'])}
            file['fmt'] = d.get('fmt') if d.get('fmt') in ('html', 'md') else None
        elif not text:
            return web.json_response({'status': 'failed', 'error': 'empty'}, status=400)
        target = d.get('device_id')
        if target in (None, '', 'all'):
            target = None
        agent = d.get('agent')
        if agent and not any(a['name'] == agent for a in known_agents()):
            agent = None                                   # 未知名稱放進系統聊天室，不信任呼叫端
        fmt = d.get('fmt') if d.get('fmt') in ('html', 'md') else None
        n = await self.send_to_devices(text[:TEXT_MAX * 4], target, agent, file, fmt)
        return web.json_response({'status': 'success' if n else 'failed', 'sent': n}, status=200 if n else 404)

    async def api_pair_start(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        if self.e2e:
            return web.json_response({'status': 'failed', 'error': 'e2e_mode'}, status=409)   # E2E 模式不用配對碼：App token 就是配對
        code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        self.pairing = {'code': code, 'expires': time.time() + PAIR_TTL, 'wrong': 0}
        self.pending_pair = {}
        log.info('pairing started (ttl=%ds)', PAIR_TTL)
        return web.json_response({'status': 'success', 'code': code, 'ttl': PAIR_TTL, 'vm_id': self.vm_id})

    async def api_pair_approve(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        sas = str((await request.json()).get('sas', '')).strip()
        p = self.pending_pair.get(sas)
        if not p or time.time() > p['expires']:
            return web.json_response({'status': 'failed', 'error': 'no_pending'}, status=404)
        del self.pending_pair[sas]
        self.devices.add(p['device_id'], p['name'], p['pub'])
        log.info('device paired id=%s', p['device_id'])
        await self.reply(p['cid'], {'t': 'pair_ok', 'device_id': p['device_id']})
        return web.json_response({'status': 'success', 'device_id': p['device_id'], 'name': p['name']})

    async def api_pair_cancel(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        for p in self.pending_pair.values():
            await self.reply(p['cid'], {'t': 'pair_denied', 'reason': 'cancelled'})
        self.pending_pair, self.pairing = {}, None
        return web.json_response({'status': 'success'})

    async def api_devices(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        out = [{'device_id': k, 'name': v['name'], 'created': v['created'], 'last_seen': v['last_seen']} for k, v in self.devices.data.items()]
        return web.json_response({'status': 'success', 'devices': out})

    async def api_revoke(self, request):
        if not self._auth(request):
            return web.json_response({'status': 'forbidden'}, status=403)
        dev_id = str((await request.json()).get('device_id', ''))
        if not self.devices.remove(dev_id):
            return web.json_response({'status': 'failed', 'error': 'unknown_device'}, status=404)
        for cid in [c for c, d in self.conns.items() if d == dev_id]:
            self._drop_session(cid)
        if self.outq is not None:
            await asyncio.to_thread(self.outq.drop_device, dev_id)
        await self.relay_send({'drop_device': dev_id, 'f': {}})
        log.info('device revoked id=%s', dev_id)
        return web.json_response({'status': 'success'})

    # ------------------------------------------------------------ relay connection loop
    async def relay_loop(self):
        url = self.cfg['relay_url'].rstrip('/') + '/ws/vm'
        headers = {'Authorization': 'Bearer ' + self.cfg['enroll_token'], 'X-Octo-Vm-Id': self.vm_id}
        delay = 1.0
        while True:
            conn = None            # 診斷:這條連線結束時記關閉碼等資訊,才分得出是誰關的(對端關閉框、EOF、本地 heartbeat 逾時)
            try:
                async with self.session.ws_connect(url, headers=headers, heartbeat=25, max_msg_size=256 * 1024) as ws:
                    self.relay_ws = ws
                    self.conns.clear()
                    self.pending_auth.clear()
                    self.hs.clear()
                    self.sessions.clear()
                    log.info('relay connected')
                    self.ping_wait, self.ping_last = None, time.time()
                    delay = 1.0
                    conn = {'ws': ws, 't0': time.time(), 'last_rx': time.time(), 'frames': 0, 'slow': 0.0}
                    async for m in ws:
                        conn['last_rx'] = time.time()
                        if m.type == aiohttp.WSMsgType.TEXT:
                            conn['frames'] += 1
                            t = time.time()
                            try:
                                await self.handle_envelope(json.loads(m.data))
                            except Exception as e:
                                log.warning('frame error: %s', type(e).__name__)
                            conn['slow'] = max(conn['slow'], time.time() - t)
            except Exception as e:
                log.warning('relay connection error: %s', type(e).__name__)
            finally:
                self.relay_ws = None
                if conn:
                    ws = conn['ws']
                    exc = ws.exception()
                    now = time.time()
                    log.info('relay connection closed code=%s exc=%s up=%ds idle=%ds frames=%d max_handler=%.1fs',
                             ws.close_code, type(exc).__name__ if exc else None, now - conn['t0'], now - conn['last_rx'], conn['frames'], conn['slow'])
            await asyncio.sleep(delay + random.uniform(0, delay / 2))
            delay = min(delay * 2, 60)

    async def housekeeping(self):
        hb_at = time.time()
        while True:
            await asyncio.sleep(5)
            now = time.time()
            if self.pairing and now > self.pairing['expires']:
                self.pairing = None
            for sas, p in list(self.pending_pair.items()):
                if now > p['expires']:
                    del self.pending_pair[sas]
                    await self.reply(p['cid'], {'t': 'pair_denied', 'reason': 'expired'})
            for cid, (_, _, exp) in list(self.pending_auth.items()):
                if now > exp:
                    del self.pending_auth[cid]
            for cid, (_, exp) in list(self.hs.items()):
                if now > exp:
                    del self.hs[cid]
            ws = self.relay_ws
            if RELAY_PING_SEC > 0 and ws is not None and not ws.closed:
                if self.ping_wait is not None:
                    if now - self.ping_wait >= RELAY_PONG_SEC:
                        log.warning('relay ping unanswered for %ds, closing the half-dead relay connection', now - self.ping_wait)
                        self.ping_wait = None
                        asyncio.ensure_future(ws.close())     # 讀取迴圈結束後 relay_loop 會重連;死連線的關閉握手最多等數秒,不卡這裡
                elif now - self.ping_last >= RELAY_PING_SEC:
                    self.ping_last = now
                    if await self.relay_send({'t': 'ping', 'n': int(now)}):    # 不是整串等於 {"t":"ping"}:那個會被執行環境代答,不經過中繼物件
                        self.ping_wait = now
            if HB_SEC > 0 and now - hb_at >= HB_SEC:
                hb_at = now
                for cid in list(self.sessions):                 # 只有內容 t=hb 的加密訊框;沒有手機連線時不送任何東西
                    await self.reply(cid, {'t': 'hb'})
            if int(now) % 300 < 5:
                self._cleanup_uploads()
                if self.outq is not None:
                    await asyncio.to_thread(self.outq.prune)

    async def run(self):
        self.session = aiohttp.ClientSession()
        app = web.Application(client_max_size=40 * 1024 * 1024)       # 只綁 127.0.0.1;/send 可帶最大 20MB 的檔案(base64 約 27MB)
        app.router.add_post('/send', self.api_send)
        app.router.add_post('/pair/start', self.api_pair_start)
        app.router.add_post('/pair/approve', self.api_pair_approve)
        app.router.add_post('/pair/cancel', self.api_pair_cancel)
        app.router.add_get('/devices', self.api_devices)
        app.router.add_post('/devices/revoke', self.api_revoke)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, '127.0.0.1', LOCAL_PORT).start()      # 只綁本機
        log.info('local API on 127.0.0.1:%d, relay=%s vm=%s', LOCAL_PORT, self.cfg['relay_url'], self.vm_id)
        await asyncio.gather(self.relay_loop(), self.housekeeping())


if __name__ == '__main__':
    try:
        asyncio.run(Gateway(load_config()).run())
    except KeyboardInterrupt:
        pass
