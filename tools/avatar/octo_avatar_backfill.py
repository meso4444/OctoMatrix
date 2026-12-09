#!/usr/bin/env python3
"""
octo_avatar_backfill.py — 餵食/玩耍素材增量補齊

新增餵食/玩耍物件後,既有用戶的 avatar 包不必整包重來(/avatar_renew):
本腳本只補 avatar/food、avatar/toy 底下「缺的」webm,既有檔案一律不覆蓋。

底圖來源(方案 A):解碼該 Agent 現有的 avatar/emojis/{happy,excited,love}.webm,
不需要 avatar 參數。物件單體(如 food/pudding.webm)完全不需要 avatar。
疊加與編碼邏輯重用 octo_generator_feed / octo_generator_play。

用法(以系統帳號執行,與 router 寫 avatar 檔案的帳號一致):
  python3 tools/avatar/octo_avatar_backfill.py --agent NAME [--dry-run]
  python3 tools/avatar/octo_avatar_backfill.py --all [--dry-run]
  python3 tools/avatar/octo_avatar_backfill.py --avatar-dir /path/to/avatar [--dry-run]
  加 --overwrite:全部物件檔重新生成並覆蓋(覆蓋前把舊檔留成 .bak,先寫暫存檔再原子替換);預設只補缺、不覆蓋

離開碼:0 全部成功(含無缺檔);1 有任何 Agent 失敗或缺底圖。
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PIL import Image

import octo_items
import octo_generator_feed as feed_gen
import octo_generator_play as play_gen

# (名稱, 生成器模組, 建檔函式名);物件清單與檔名規則在 octo_items
KINDS = (
    ('feed', feed_gen, 'build_feed_files'),
    ('play', play_gen, 'build_play_files'),
)


def expected_files():
    """所有物件應有的檔案(相對 avatar/):{rel: kind}。每個物件 1 個單體 + 每個表情 1 個疊加。"""
    out = {}
    for kind, item_ids in octo_items.IDS.items():
        for item_id in item_ids:
            out[octo_items.item_rel(kind, item_id)] = kind
            for mood in octo_items.MOODS:
                out[octo_items.overlay_rel(kind, item_id, mood)] = kind
    return out


def missing_files(avatar_dir):
    return {rel: kind for rel, kind in expected_files().items()
            if not os.path.exists(os.path.join(avatar_dir, rel))}


def decode_webm_frames(path):
    """解碼帶 alpha 的 VP9 webm 為 RGBA 影格清單(須指定 libvpx-vp9 解碼器才保留 alpha)。"""
    with tempfile.TemporaryDirectory(prefix='octo_backfill_') as tmp:
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-c:v', 'libvpx-vp9', '-i', path,
             '-pix_fmt', 'rgba', os.path.join(tmp, 'f_%03d.png')],
            check=True, capture_output=True)
        names = sorted(n for n in os.listdir(tmp) if n.endswith('.png'))
        frames = []
        for n in names:
            with Image.open(os.path.join(tmp, n)) as im:
                frames.append(im.convert('RGBA').copy())
    if not frames:
        raise RuntimeError(f'解碼不到任何影格: {path}')
    return frames


def _like_dir(path, ref):
    """新建的檔案/目錄比照 avatar 目錄的擁有者(以 root 執行時),避免留下 root 專屬檔。"""
    try:
        st = os.stat(ref)
        os.chown(path, st.st_uid, st.st_gid)
    except (PermissionError, OSError):
        pass


def _write_new(avatar_dir, rel, data, overwrite=False):
    """原子寫入;目標已存在時,預設不覆蓋,overwrite=True 則先把舊檔留成 .bak 再替換。回傳是否寫入。"""
    dest = os.path.join(avatar_dir, rel)
    ddir = os.path.dirname(dest)
    if not os.path.isdir(ddir):
        os.makedirs(ddir, exist_ok=True)
        _like_dir(ddir, avatar_dir)
    if os.path.exists(dest) and not overwrite:
        return False
    tmp = os.path.join(ddir, f'.{os.path.basename(dest)}.tmp')
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        _like_dir(tmp, avatar_dir)
        if os.path.exists(dest):
            bak = dest + '.bak'
            shutil.copy2(dest, bak)
            _like_dir(bak, avatar_dir)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return True


def backfill_avatar_dir(avatar_dir, dry_run=False, log=print, overwrite=False):
    """補齊單一 avatar 目錄(overwrite=True 時全部物件檔重生並覆蓋)。回傳 (written, skipped, failed) 三個相對路徑清單。"""
    written, skipped, failed = [], [], []
    missing = expected_files() if overwrite else missing_files(avatar_dir)
    if not missing:
        log('  無缺檔')
        return written, skipped, failed
    if dry_run:
        for rel in sorted(missing):
            log(f'  [dry-run] {"覆蓋" if overwrite else "缺"} {rel}')
        return written, skipped, failed

    # 底圖:需要疊加檔的表情才解碼;單體不需要
    need_moods = set()
    for rel in missing:
        for kind, item_ids in octo_items.IDS.items():
            for item_id in item_ids:
                for mood in octo_items.MOODS:
                    if rel == octo_items.overlay_rel(kind, item_id, mood):
                        need_moods.add(mood)
    base_cache, bad_moods = {}, set()
    for mood in sorted(need_moods):
        src = os.path.join(avatar_dir, 'emojis', f'{mood}.webm')
        try:
            if not os.path.exists(src):
                raise FileNotFoundError(src)
            base_cache[mood] = decode_webm_frames(src)
        except Exception as e:
            bad_moods.add(mood)
            log(f'  ⚠️ 缺底圖 {mood}: {e}')

    def base_frame_fn(fi, mood):
        frames = base_cache[mood]
        return frames[fi % len(frames)]

    n_base = min((len(v) for v in base_cache.values()), default=12)
    for kind, gen, fn_name in KINDS:
        want = {rel for rel, k in missing.items() if k == kind}
        # 底圖缺的表情,其疊加檔無法生成,直接列為失敗
        for rel in sorted(want):
            for item_id in octo_items.IDS[kind]:
                for mood in bad_moods:
                    if rel == octo_items.overlay_rel(kind, item_id, mood):
                        failed.append(rel)
        want -= set(failed)
        if not want:
            continue
        try:
            files = getattr(gen, fn_name)(base_frame_fn, n_base, verbose=False, wanted=want)
        except Exception as e:
            log(f'  ❌ {kind} 生成失敗: {e}')
            failed.extend(sorted(want))
            continue
        for rel, data in sorted(files.items()):
            try:
                if _write_new(avatar_dir, rel, data, overwrite):
                    written.append(rel)
                else:
                    skipped.append(rel)
            except Exception as e:
                log(f'  ❌ 寫入失敗 {rel}: {e}')
                failed.append(rel)
    for rel in written:
        log(f'  ✅ 補 {rel}')
    return written, skipped, failed


def main():
    ap = argparse.ArgumentParser(description='餵食/玩耍素材增量補齊')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--agent', help='只處理指定 Agent')
    g.add_argument('--all', action='store_true', help='處理 config 內全部 Agent')
    g.add_argument('--avatar-dir', help='直接指定 avatar 目錄(測試用)')
    ap.add_argument('--dry-run', action='store_true', help='只列出缺檔,不生成不寫入')
    ap.add_argument('--overwrite', action='store_true', help='全部物件檔重新生成並覆蓋(舊檔留 .bak);預設只補缺')
    args = ap.parse_args()

    targets = []
    if args.avatar_dir:
        targets.append(('(avatar-dir)', args.avatar_dir))
    else:
        import config
        base = os.path.join(ROOT, 'agent_home')
        names = [a['name'] for a in config.AGENTS]
        if args.agent:
            info = config.get_agent_info(args.agent)
            if not info:
                print(f'❌ 找不到 Agent: {args.agent}')
                return 1
            names = [info['name']]
        targets = [(n, os.path.join(base, n, 'avatar')) for n in names]

    rc = 0
    for name, avatar_dir in targets:
        print(f'[{name}] {avatar_dir}')
        if not os.path.isdir(avatar_dir):
            print('  ⚠️ avatar 目錄不存在,跳過')
            rc = 1
            continue
        try:
            written, skipped, failed = backfill_avatar_dir(avatar_dir, dry_run=args.dry_run, overwrite=args.overwrite)
        except Exception as e:
            print(f'  ❌ 失敗: {e}')
            rc = 1
            continue
        if failed:
            rc = 1
        print(f'  結果: 補 {len(written)} / 略過 {len(skipped)} / 失敗 {len(failed)}')
    return rc


if __name__ == '__main__':
    sys.exit(main())
