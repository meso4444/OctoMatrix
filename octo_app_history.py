"""
Octo App 聊天歷史(VM 端)。

- 每個奧可托聊天室的對話文字存在 SQLite(octo_app_state/history.db，檔案 0600、資料夾 0700，只有 gateway 帳號讀得到)。
- 檔案與貼圖只存中繼資料(名稱、類型、大小、說明文字)，不存內容。
- 手機只留最新 500 則，更早的從這裡召回(往上翻頁)，或依日期取回那一天的紀錄。
- 寫入失敗不得影響收發：呼叫端自己 try/except。
"""
import calendar
import json
import os
import re
import sqlite3
import threading
import time

DAY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
PAGE_DEFAULT = 50
PAGE_MAX = 100
FRAME_BUDGET = 48 * 1024          # 單一 hist 訊框的內容上限(中繼訊框上限 64KB)
TEXT_CAP = 16000                  # 單則文字回傳上限(超過截斷，原文仍在資料庫)
KW_MAX = 64                       # 關鍵字長度上限
AROUND_PAGE = 25                  # 跳轉落點前後各取幾則
_COLS = 'hid, dir, ts, kind, text, fmt, fname, mime, size'


class History:
    def __init__(self, path):
        d = os.path.dirname(path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        if not os.path.exists(path):
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(path, 0o600)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        with self.lock:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=NORMAL')
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS messages ("
                "hid INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL, dir TEXT NOT NULL, ts INTEGER NOT NULL, "
                "kind TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', fmt TEXT, fname TEXT, mime TEXT, size INTEGER, device TEXT)")
            self.db.execute('CREATE INDEX IF NOT EXISTS ix_room_hid ON messages(room, hid)')
            self.db.execute('CREATE INDEX IF NOT EXISTS ix_room_ts ON messages(room, ts)')

    def add(self, room, direction, kind, text='', fmt=None, fname=None, mime=None, size=None, device=None, ts=None):
        """寫一則，回傳 hid。direction: 'in'=奧可托傳給用戶、'out'=用戶傳給奧可托。"""
        with self.lock:
            cur = self.db.execute(
                'INSERT INTO messages(room, dir, ts, kind, text, fmt, fname, mime, size, device) VALUES (?,?,?,?,?,?,?,?,?,?)',
                (room, direction, int(ts if ts is not None else time.time()), kind, text or '', fmt, fname, mime, size, device))
            return cur.lastrowid

    @staticmethod
    def day_range(day, tz_minutes):
        """使用者當地某一天 00:00 到 24:00 對應的 UTC 秒區間。tz_minutes = 當地比 UTC 快幾分鐘。"""
        if not isinstance(day, str) or not DAY_RE.match(day):
            raise ValueError('bad_day')
        y, m, d = (int(x) for x in day.split('-'))
        try:
            start = calendar.timegm((y, m, d, 0, 0, 0)) - int(tz_minutes) * 60
        except (ValueError, OverflowError):
            raise ValueError('bad_day')
        return start, start + 86400

    @staticmethod
    def like_pattern(kw):
        """關鍵字 -> LIKE 樣式(跳脫 \\ % _，前後加 %)。空白、非字串、過長都視為壞請求。"""
        if not isinstance(kw, str):
            raise ValueError('bad_kw')
        kw = kw.strip()
        if not kw or len(kw) > KW_MAX:
            raise ValueError('bad_kw')
        return '%' + kw.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'

    def page(self, room, mode, before_hid=None, after_hid=0, day=None, tz_minutes=0, limit=PAGE_DEFAULT, kw=None, budget=FRAME_BUDGET):
        """回傳 (items, more)。
        mode='before'：hid 小於 before_hid(沒給就從最新)的最新 limit 則，往更早翻頁用；items 依時間由舊到新。
        mode='after'：hid 大於 after_hid 的最舊 limit 則，往更晚翻頁用；items 由舊到新。
        mode='day'：當地那一天的訊息，從 after_hid 之後起，每頁 limit 則；items 由舊到新。
        mode='kw'：文字(或檔案名稱)含關鍵字的訊息，hid 小於 before_hid(沒給就從最新)的最新 limit 則；items 由新到舊。"""
        limit = max(1, min(int(limit), PAGE_MAX))
        if mode == 'kw':
            pat = self.like_pattern(kw)
            bh = int(before_hid) if before_hid is not None else None
            sql = (f'SELECT {_COLS} FROM messages WHERE room=? AND (text LIKE ? ESCAPE \'\\\' OR fname LIKE ? ESCAPE \'\\\')'
                   + (' AND hid<?' if bh is not None else '') + ' ORDER BY hid DESC LIMIT ?')
            args = (room, pat, pat) + ((bh,) if bh is not None else ()) + (limit + 1,)
        elif mode == 'after':
            sql = f'SELECT {_COLS} FROM messages WHERE room=? AND hid>? ORDER BY hid ASC LIMIT ?'
            args = (room, int(after_hid or 0), limit + 1)
        elif mode == 'before':
            bh = int(before_hid) if before_hid is not None else None
            sql = f'SELECT {_COLS} FROM messages WHERE room=?' + (' AND hid<?' if bh is not None else '') + ' ORDER BY hid DESC LIMIT ?'
            args = (room,) + ((bh,) if bh is not None else ()) + (limit + 1,)
        elif mode == 'day':
            tz = max(-840, min(840, int(tz_minutes)))
            start, end = self.day_range(day, tz)
            sql = f'SELECT {_COLS} FROM messages WHERE room=? AND ts>=? AND ts<? AND hid>? ORDER BY hid ASC LIMIT ?'
            args = (room, start, end, int(after_hid or 0), limit + 1)
        else:
            raise ValueError('bad_mode')
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        items = [self._item(r) for r in rows]
        # 控制單一訊框大小：超過就從「離起點較遠」的一端丟掉，並標示還有更多
        size = 0
        kept = []
        for it in items:                       # before: 由新到舊；day: 由舊到新
            s = len(json.dumps(it, ensure_ascii=False))
            if kept and size + s > budget:
                more = True
                break
            kept.append(it)
            size += s
        if mode == 'before':
            kept.reverse()                     # 回傳依時間由舊到新
        return kept, more

    def has_before(self, room, hid):
        with self.lock:
            return self.db.execute('SELECT 1 FROM messages WHERE room=? AND hid<? LIMIT 1', (room, int(hid))).fetchone() is not None

    def has_after(self, room, hid):
        with self.lock:
            return self.db.execute('SELECT 1 FROM messages WHERE room=? AND hid>? LIMIT 1', (room, int(hid))).fetchone() is not None

    def around(self, room, anchor, limit=AROUND_PAGE):
        """跳轉落點：anchor 那則加上它前後各 limit 則，回傳 (items 由舊到新, 前面還有嗎, 後面還有嗎)。
        前後各只用半個訊框的預算，合起來才放得進中繼的訊框上限。"""
        anchor = int(anchor)
        with self.lock:
            ok = self.db.execute('SELECT 1 FROM messages WHERE room=? AND hid=?', (room, anchor)).fetchone()
        if not ok:
            raise ValueError('bad_anchor')
        half = FRAME_BUDGET // 2
        older, more_before = self.page(room, 'before', before_hid=anchor + 1, limit=limit + 1, budget=half)   # 含落點本身
        newer, more_after = self.page(room, 'after', after_hid=anchor, limit=limit, budget=half)
        return older + newer, more_before, more_after

    @staticmethod
    def _item(r):
        it = {'hid': r[0], 'dir': r[1], 'ts': r[2], 'kind': r[3], 'text': (r[4] or '')[:TEXT_CAP]}
        for key, val in zip(('fmt', 'fname', 'mime', 'size'), r[5:9]):
            if val is not None:
                it[key] = val
        return it
