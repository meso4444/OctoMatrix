"""
play.py — 玩耍奧可托(與餵食為互相獨立的功能,不共用程式與參數)

職責(僅此檔,不 import config / router,方便單元測試):
  1. 物件表(5 款)與編號解析
  2. 計次狀態檔(agent_home/<Agent>/avatar_state/play_count.txt,內容只有一個整數)
  3. 預先生成的 sticker 路徑(avatar/toy)

計次規則(由 router 以高權服務帳號執行,agent 帳號對 avatar_state/ 唯讀):
  - 檔案 mtime 的日期不是今天 → 視為 0(惰性歸零,不依賴 0:00 排程)
  - 目前數字 >= daily_limit → 'full'(拒絕,不寫檔)
  - 目前數字落在 cooldown_counts 且距上次成功不到 cooldown_sec → 'cooldown'(拒絕,不寫檔,
    不可更新 mtime,否則冷卻會被無限延長)
  - 否則 'ok':寫入 數字+1(整個判斷與寫入包在 flock 內,連按兩次不會重複計次)
"""
import fcntl
import os
import random
import sys
import time
from datetime import datetime

# 檔名規則與物件 ID 來自 tools/avatar/octo_items(純資料);只讀它,不載入 PIL
_AVATAR_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tools', 'avatar')
if _AVATAR_TOOLS not in sys.path:
    sys.path.append(_AVATAR_TOOLS)
import octo_items  # noqa: E402

# (編號, 檔名 ID, 顯示名稱) — 唯一來源:按鈕提示、router 驗證、生成器檔名都由此對應
ITEMS = [
    (1, 'bubbles', '泡泡'),
    (2, 'sailboat', '帆船'),
    (3, 'pinwheel', '風車'),
    (4, 'paperplane', '紙飛機'),
    (5, 'train', '小火車'),
    (6, 'blocks', '積木'),
    (7, 'bounceball', '彈跳球'),
    (8, 'xylophone', '木琴'),
]

MOODS = octo_items.MOODS

# 載入時檢查:ITEMS 的物件 ID 必須與 octo_items.IDS 完全一致(多了或少了就報錯),避免兩邊不同步
if [item_id for _n, item_id, _name in ITEMS] != list(octo_items.IDS['play']):
    raise ImportError(f"play.ITEMS 與 octo_items.IDS['play'] 不一致: {[i for _n, i, _x in ITEMS]} != {list(octo_items.IDS['play'])}")

STATE_DIR_NAME = 'avatar_state'
COUNT_FILE_NAME = 'play_count.txt'
LOCK_FILE_NAME = '.play.lock'


def get_item(arg):
    """把使用者輸入的編號轉成 (id, 名稱);非法輸入回傳 None。"""
    arg = (arg or '').strip()
    if not arg.isdigit():
        return None
    num = int(arg)
    for n, item_id, name in ITEMS:
        if n == num:
            return item_id, name
    return None


def menu_text():
    """例如:1 泡泡、2 帆船、3 風車"""
    return '、'.join(f'{n} {name}' for n, _id, name in ITEMS)


def item_sticker_rel(item_id):
    """物件單體 sticker 的相對路徑(相對 agent 家目錄)。"""
    return "avatar/" + octo_items.item_rel('play', item_id)


def overlay_sticker_rel(item_id, mood):
    """物件疊加 emoji 的 sticker 相對路徑。"""
    return "avatar/" + octo_items.overlay_rel('play', item_id, mood)


def pick_overlay_rel(agent_dir, item_id, rng=random):
    """從 happy/excited/love 三款中隨機挑一個實際存在的檔案;一個都沒有回傳 None。"""
    existing = [overlay_sticker_rel(item_id, m) for m in MOODS
                if os.path.exists(os.path.join(agent_dir, overlay_sticker_rel(item_id, m)))]
    return rng.choice(existing) if existing else None


def count_file_path(agent_dir):
    return os.path.join(agent_dir, STATE_DIR_NAME, COUNT_FILE_NAME)


def _read_count(path, now_ts):
    """回傳 (目前有效次數, 上次成功時間戳或 None)。檔案不存在、內容壞掉、跨日一律視為 0。"""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return 0, None
    if datetime.fromtimestamp(st.st_mtime).date() != datetime.fromtimestamp(now_ts).date():
        return 0, None
    try:
        with open(path, 'r') as f:
            n = int(f.read().strip())
    except (ValueError, OSError):
        return 0, None
    return max(n, 0), st.st_mtime


def try_count(agent_dir, daily_limit, cooldown_sec, cooldown_counts, now_ts=None):
    """
    判斷並(通過時)計次。回傳 (status, count):
      'ok'       通過,count 為寫入後的次數
      'cooldown' 冷卻中,count 為目前次數(未寫檔)
      'full'     今日已滿,count 為目前次數(未寫檔)
    """
    now_ts = time.time() if now_ts is None else now_ts
    state_dir = os.path.join(agent_dir, STATE_DIR_NAME)
    os.makedirs(state_dir, exist_ok=True)
    path = count_file_path(agent_dir)
    with open(os.path.join(state_dir, LOCK_FILE_NAME), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            n, last_ts = _read_count(path, now_ts)
            if n >= daily_limit:
                return 'full', n
            if n in cooldown_counts and last_ts is not None and (now_ts - last_ts) < cooldown_sec:
                return 'cooldown', n
            tmp = path + '.tmp'
            with open(tmp, 'w') as f:
                f.write(str(n + 1))
            os.replace(tmp, path)
            os.utime(path, (now_ts, now_ts))
            return 'ok', n + 1
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
