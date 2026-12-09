#!/usr/bin/env python3
"""
octo_avatar_backfill.py — incremental backfill of the feed/play assets

After feed/play items are added, an existing user's avatar package does not have to be redone entirely (/avatar_renew):
this script only fills in the "missing" webm files under avatar/food and avatar/toy, and never overwrites existing files.

Base image source (plan A): decode the Agent's existing avatar/emojis/{happy,excited,love}.webm,
so no avatar parameter is needed. Standalone items (e.g. food/pudding.webm) do not need the avatar at all.
The overlay and encoding logic reuses octo_generator_feed / octo_generator_play.

Usage (run as the system account, the same account the router uses to write avatar files):
  python3 tools/avatar/octo_avatar_backfill.py --agent NAME [--dry-run]
  python3 tools/avatar/octo_avatar_backfill.py --all [--dry-run]
  python3 tools/avatar/octo_avatar_backfill.py --avatar-dir /path/to/avatar [--dry-run]
  add --overwrite: regenerate and overwrite all item files (the old file is kept as .bak before overwriting, a temp file is written first and then atomically replaced); by default only missing files are filled in and nothing is overwritten

Exit code: 0 all succeeded (including nothing missing); 1 any Agent failed or lacks a base image.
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

# (name, generator module, file-building function name); the item list and file-name rules are in octo_items
KINDS = (
    ('feed', feed_gen, 'build_feed_files'),
    ('play', play_gen, 'build_play_files'),
)


def expected_files():
    """All files every item should have (relative to avatar/): {rel: kind}. One standalone file per item + one overlay per expression."""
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
    """Decode a VP9 webm with alpha into a list of RGBA frames (the libvpx-vp9 decoder must be specified for alpha to be kept)."""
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
        raise RuntimeError(f'Could not decode any frames: {path}')
    return frames


def _like_dir(path, ref):
    """Newly created files/directories follow the owner of the avatar directory (when run as root), to avoid leaving root-only files."""
    try:
        st = os.stat(ref)
        os.chown(path, st.st_uid, st.st_gid)
    except (PermissionError, OSError):
        pass


def _write_new(avatar_dir, rel, data, overwrite=False):
    """Atomic write; when the target already exists it is not overwritten by default, and with overwrite=True the old file is kept as .bak before replacing. Returns whether anything was written."""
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
    """Backfill a single avatar directory (with overwrite=True all item files are regenerated and overwritten). Returns three lists of relative paths: (written, skipped, failed)."""
    written, skipped, failed = [], [], []
    missing = expected_files() if overwrite else missing_files(avatar_dir)
    if not missing:
        log('  nothing missing')
        return written, skipped, failed
    if dry_run:
        for rel in sorted(missing):
            log(f'  [dry-run] {"overwrite" if overwrite else "missing"} {rel}')
        return written, skipped, failed

    # Base image: only decode the expressions that need overlay files; standalone items do not need it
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
            log(f'  ⚠️ missing base image {mood}: {e}')

    def base_frame_fn(fi, mood):
        frames = base_cache[mood]
        return frames[fi % len(frames)]

    n_base = min((len(v) for v in base_cache.values()), default=12)
    for kind, gen, fn_name in KINDS:
        want = {rel for rel, k in missing.items() if k == kind}
        # For an expression whose base image is missing, its overlay files cannot be generated, so list them directly as failed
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
            log(f'  ❌ {kind} generation failed: {e}')
            failed.extend(sorted(want))
            continue
        for rel, data in sorted(files.items()):
            try:
                if _write_new(avatar_dir, rel, data, overwrite):
                    written.append(rel)
                else:
                    skipped.append(rel)
            except Exception as e:
                log(f'  ❌ write failed {rel}: {e}')
                failed.append(rel)
    for rel in written:
        log(f'  ✅ filled {rel}')
    return written, skipped, failed


def main():
    ap = argparse.ArgumentParser(description='Incremental backfill of the feed/play assets')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--agent', help='process only the given Agent')
    g.add_argument('--all', action='store_true', help='process all Agents in config')
    g.add_argument('--avatar-dir', help='specify the avatar directory directly (for testing)')
    ap.add_argument('--dry-run', action='store_true', help='only list missing files; generate and write nothing')
    ap.add_argument('--overwrite', action='store_true', help='regenerate and overwrite all item files (old files kept as .bak); by default only missing files are filled in')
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
                print(f'❌ Agent not found: {args.agent}')
                return 1
            names = [info['name']]
        targets = [(n, os.path.join(base, n, 'avatar')) for n in names]

    rc = 0
    for name, avatar_dir in targets:
        print(f'[{name}] {avatar_dir}')
        if not os.path.isdir(avatar_dir):
            print('  ⚠️ avatar directory does not exist, skipping')
            rc = 1
            continue
        try:
            written, skipped, failed = backfill_avatar_dir(avatar_dir, dry_run=args.dry_run, overwrite=args.overwrite)
        except Exception as e:
            print(f'  ❌ failed: {e}')
            rc = 1
            continue
        if failed:
            rc = 1
        print(f'  Result: filled {len(written)} / skipped {len(skipped)} / failed {len(failed)}')
    return rc


if __name__ == '__main__':
    sys.exit(main())
