"""
Octo App 離線佇列(VM 端)。

- VM 送給手機的 msg/file 訊框，先寫進這裡再送出；手機 ack(seq) 後才刪。手機離線或重連時，
  由 gateway 在裝置驗證成功(auth_ok)後依序補送。中繼不暫存任何訊息。
- 每個裝置各自一個佇列，序號為 gateway 的每裝置 s_seq。ack 是「刪除 seq 以下」，重複與亂序都無害。
- 上限(每裝置訊框數、位元組)與存活時間到了就丟最舊。檔案 0600、資料夾 0700。
- 寫入失敗不得影響收發：呼叫端自己 try/except。
"""
import json
import os
import sqlite3
import threading
import time


class OutQueue:
    def __init__(self, path, max_frames=2500, max_bytes=64 * 1024 * 1024, ttl=86400):
        self.max_frames, self.max_bytes, self.ttl = max_frames, max_bytes, ttl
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
                'CREATE TABLE IF NOT EXISTS outbound ('
                'device TEXT NOT NULL, seq INTEGER NOT NULL, ts REAL NOT NULL, size INTEGER NOT NULL, frame TEXT NOT NULL, '
                'PRIMARY KEY (device, seq))')

    def add(self, device, seq, frame):
        """寫入一個訊框並套用該裝置的上限(超過丟最舊)。"""
        raw = json.dumps(frame, separators=(',', ':'))
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO outbound(device, seq, ts, size, frame) VALUES (?,?,?,?,?)',
                            (device, seq, time.time(), len(raw), raw))
            n, total = self.db.execute('SELECT COUNT(*), COALESCE(SUM(size),0) FROM outbound WHERE device=?', (device,)).fetchone()
            if n > self.max_frames or total > self.max_bytes:
                rows = self.db.execute('SELECT seq, size FROM outbound WHERE device=? ORDER BY seq', (device,)).fetchall()
                drop_to = None
                for s, sz in rows:
                    if n <= self.max_frames and total <= self.max_bytes:
                        break
                    drop_to, n, total = s, n - 1, total - sz
                if drop_to is not None:
                    self.db.execute('DELETE FROM outbound WHERE device=? AND seq<=?', (device, drop_to))

    def ack(self, device, seq):
        with self.lock:
            self.db.execute('DELETE FROM outbound WHERE device=? AND seq<=?', (device, seq))

    def pending(self, device):
        """依序號回傳尚未 ack 且未過期的訊框(dict 列表)。"""
        with self.lock:
            self.db.execute('DELETE FROM outbound WHERE ts<?', (time.time() - self.ttl,))
            rows = self.db.execute('SELECT frame FROM outbound WHERE device=? ORDER BY seq', (device,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def drop_device(self, device):
        with self.lock:
            self.db.execute('DELETE FROM outbound WHERE device=?', (device,))

    def prune(self):
        with self.lock:
            self.db.execute('DELETE FROM outbound WHERE ts<?', (time.time() - self.ttl,))
