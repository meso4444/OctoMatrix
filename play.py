"""
play.py — playing with the Octo (independent of feeding: no shared code or parameters)

Responsibilities (this file only; it does not import config / router, which keeps unit tests easy):
  1. Item table (5 kinds) and number parsing
  2. Count state file (agent_home/<Agent>/avatar_state/play_count.txt, containing a single integer)
  3. Paths of the pre-generated stickers (avatar/toy)

Counting rules (run by the router under a privileged service account; the agent account has read-only access to avatar_state/):
  - the date of the file's mtime is not today -> treated as 0 (lazy reset, no dependence on a 00:00 schedule)
  - current number >= daily_limit -> 'full' (rejected, nothing written)
  - current number is in cooldown_counts and less than cooldown_sec since the last success -> 'cooldown' (rejected, nothing written,
    the mtime must not be updated, otherwise the cooldown would be extended indefinitely)
  - otherwise 'ok': write number+1 (the whole check and write are inside a flock, so pressing twice in a row is not counted twice)
"""
import fcntl
import os
import random
import sys
import time
from datetime import datetime

# File-name rules and item IDs come from tools/avatar/octo_items (pure data); only read it, do not load PIL
_AVATAR_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tools', 'avatar')
if _AVATAR_TOOLS not in sys.path:
    sys.path.append(_AVATAR_TOOLS)
import octo_items  # noqa: E402

# (number, file-name ID, display name) — the single source: button prompts, router validation and generator file names all map from here
ITEMS = [
    (1, 'bubbles', 'Bubbles'),
    (2, 'sailboat', 'Sailboat'),
    (3, 'pinwheel', 'Pinwheel'),
    (4, 'paperplane', 'Paper Plane'),
    (5, 'train', 'Toy Train'),
    (6, 'blocks', 'Blocks'),
    (7, 'bounceball', 'Bouncy Ball'),
    (8, 'xylophone', 'Xylophone'),
]

MOODS = octo_items.MOODS

# Checked at load time: the item IDs in ITEMS must match octo_items.IDS exactly (an error if there are extras or missing ones), so the two sides cannot drift apart
if [item_id for _n, item_id, _name in ITEMS] != list(octo_items.IDS['play']):
    raise ImportError(f"play.ITEMS and octo_items.IDS['play'] mismatch: {[i for _n, i, _x in ITEMS]} != {list(octo_items.IDS['play'])}")

STATE_DIR_NAME = 'avatar_state'
COUNT_FILE_NAME = 'play_count.txt'
LOCK_FILE_NAME = '.play.lock'


def get_item(arg):
    """Convert the number typed by the user into (id, name); invalid input returns None."""
    arg = (arg or '').strip()
    if not arg.isdigit():
        return None
    num = int(arg)
    for n, item_id, name in ITEMS:
        if n == num:
            return item_id, name
    return None


def menu_text():
    """For example: 1 Bubbles, 2 Sailboat, 3 Pinwheel"""
    return ', '.join(f'{n} {name}' for n, _id, name in ITEMS)


def item_sticker_rel(item_id):
    """Relative path of the standalone item sticker (relative to the agent home directory)."""
    return "avatar/" + octo_items.item_rel('play', item_id)


def overlay_sticker_rel(item_id, mood):
    """Relative path of the item-overlay emoji sticker."""
    return "avatar/" + octo_items.overlay_rel('play', item_id, mood)


def pick_overlay_rel(agent_dir, item_id, rng=random):
    """Randomly pick one existing file among happy/excited/love; returns None if none exist."""
    existing = [overlay_sticker_rel(item_id, m) for m in MOODS
                if os.path.exists(os.path.join(agent_dir, overlay_sticker_rel(item_id, m)))]
    return rng.choice(existing) if existing else None


def count_file_path(agent_dir):
    return os.path.join(agent_dir, STATE_DIR_NAME, COUNT_FILE_NAME)


def _read_count(path, now_ts):
    """Return (current effective count, last success timestamp or None). A missing file, corrupt content or a day change all count as 0."""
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
    Check and (when it passes) count. Returns (status, count):
      'ok'       passed, count is the number after writing
      'cooldown' in cooldown, count is the current number (nothing written)
      'full'     today's limit reached, count is the current number (nothing written)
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
