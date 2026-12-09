"""
octo_item_engine.py — shared engine for the feed/play items

Everything shared by all items (the standard modules under octo_items/) is written once, here:
  - canvas constants, upscaling, VP9 transparent WebM encoding
  - the "sinking into the electronic sea" animation of a standalone food item
  - the expression timeline (0-23 happy, 24-29 love), the falling ease, bite crumbs, golden sparkles
  - the "three bites" way of eating food (bite_overlay)
  - assembling an item into webm files (build_item_files, shared by feeding and play; the list and file-name rules come from octo_items)

Item modules only provide the drawing and parameters; see octo_items/__init__.py for the interface. Item modules do not draw the octopus:
the overlay returns a pure item layer, which is composited here onto the user's actual avatar.
"""
import math
import subprocess
import os
import tempfile

from PIL import Image, ImageDraw

import octo_items

BASE = 64
SCALE = 8
NFRAMES = 30
FPS = 10
OUT_SZ = BASE * SCALE
PI = math.pi
TRANS = (0, 0, 0, 0)
GOLD_C = (255, 215, 60, 255)

# Expression timeline: 0-23 happy (smiling eyes), 24-29 love (heart eyes)
MOODS = ['happy'] * 24 + ['love'] * 6
# Bite progress of the food: 0 whole / 1 two thirds left / 2 one third left / 3 finished (the bite changes at frames 14, 19, 24)
BITE = [0] * 14 + [1] * 5 + [2] * 5 + [3] * 6


def canvas():
    return Image.new('RGBA', (BASE, BASE), TRANS)


def upscale(img):
    return img.resize((OUT_SZ, OUT_SZ), Image.NEAREST).convert('RGBA')


# ── Standalone food: sinking into the electronic sea ──────────────────────────────────
def _paste_shifted(bg, src, y_shift):
    src_top = max(0, -y_shift)
    dst_top = max(0, y_shift)
    height = min(BASE - src_top, BASE - dst_top)
    if height <= 0:
        return
    crop = src.crop((0, src_top, BASE, src_top + height))
    bg.alpha_composite(crop, dest=(0, dst_top))


def sinking_frames(draw_fn):
    """The item enters the water from above (-10) and sinks to the bottom (+74), 30 frames; draw_fn(fi) returns a 64x64 item layer."""
    frames = []
    for fi in range(NFRAMES):
        t = fi / NFRAMES
        cy = int(-10 + t * 84)
        y_shift = cy - 32

        bg = canvas()
        d = ImageDraw.Draw(bg)

        glow_start = 36                                   # deep-sea gradient
        for wy in range(glow_start, BASE):
            wa = int((wy - glow_start) / (BASE - glow_start) * 72)
            d.line([0, wy, BASE - 1, wy], fill=(0, 45, 110, wa))

        if -8 <= cy <= 18:                                # ripple on entering the water
            rp = (cy + 8) / 26
            rr = max(1, int(rp * 11))
            ra = int((1 - rp * 0.9) * 155)
            ry = max(1, min(BASE - 2, cy + 10))
            if ra > 20:
                d.ellipse([32 - rr * 2, ry - rr // 2, 32 + rr * 2, ry + rr // 2],
                          outline=(0, 210, 232, ra), width=1)

        for b in range(5):                                # rising bubbles
            bph = (t + b * 0.2) % 1.0
            bx = 8 + b * 12
            by = int(58 - bph * 72)
            if 0 <= by < BASE:
                ba = int(70 + math.sin(bph * PI) * 55)
                d.ellipse([bx - 1, by - 1, bx + 1, by + 1], outline=(0, 200, 228, ba))

        _paste_shifted(bg, draw_fn(fi), y_shift)
        frames.append(bg)
    return frames


# ── Small helpers shared by the eat/play animations ──────────────────────────────────
def fall(fi, start, delta):
    """The item eases down (ease-out, first 9 frames) from start to start+delta and stops there; returns y."""
    if fi <= 8:
        ft = fi / 8
        return int(start + (1 - (1 - ft) ** 2) * delta)
    return start + delta


def sparkles(d, fi):
    """Golden sparkles of the satisfied phase (frames 25-29)."""
    if fi < 25:
        return
    st = (fi - 25) / 4
    for i, (sx, sy) in enumerate([(26, 22), (38, 20), (32, 17), (24, 27), (40, 26)]):
        a = int(220 * math.sin(((st + i * 0.22) % 1.0) * PI))
        if a > 20:
            d.point([sx, sy], fill=(*GOLD_C[:3], a))
            for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                d.point([sx + dx, sy + dy], fill=(*GOLD_C[:3], a // 3))


def sway_frame(fn, fi):
    """Standalone food: fn(d, cx, cy) is drawn in the centre of the frame and sways slightly left and right (±1px)."""
    img = canvas()
    sway = round(math.sin(fi / NFRAMES * 2 * PI * 2) * 1.2)
    fn(ImageDraw.Draw(img), 32 + sway, 32)
    return img


_CRUMB_POINTS = [(28, 33), (35, 32), (31, 30), (34, 36)]    # positions of the bitten-off crumbs (frames 14, 19, 24), colour decided by spec['crumb']


def bite_overlay(spec, fi):
    """Overlay of the food being finished in "three bites" (without the octopus).
    spec: fn draws the food fn(d, cx, cy, **part) / dy vertical fine-tuning / crumb bite-crumb colour /
          left, span three-bite cuts (left-edge offset, bitable width, split evenly into three bites) or cuts two cut x offsets /
          split True: eat only the flesh and leave the rind / keep_tail True: the shrimp tail is still left after eating."""
    layer = canvas()
    cy = fall(fi, 8, 29) + spec['dy']
    cx = 32
    bite = BITE[fi]
    sway = {10: 1, 11: -1}.get(fi, 0)

    def cut_x():
        if spec.get('cuts'):
            return cx + spec['cuts'][bite - 1]
        return cx + spec['left'] + round(bite / 3 * spec['span'])

    def bite_marks(drw, x0):
        drw.rectangle([0, 0, x0, BASE], fill=(0, 0, 0, 0))
        for oy in (-3, -1, 1, 3):                         # jagged bite marks
            drw.ellipse([x0 - 1, cy + oy - 1, x0 + 2, cy + oy + 2], fill=(0, 0, 0, 0))

    if spec.get('split'):
        rind = canvas()
        spec['fn'](ImageDraw.Draw(rind), cx + sway, cy, part='rind')
        layer.alpha_composite(rind)
        if bite < 3:
            flesh = canvas()
            fd = ImageDraw.Draw(flesh)
            spec['fn'](fd, cx + sway, cy, part='flesh')
            if bite:
                bite_marks(fd, cut_x())
            layer.alpha_composite(flesh)
    elif bite < 3 or spec.get('keep_tail'):
        food = canvas()
        fd = ImageDraw.Draw(food)
        if bite == 3:
            spec['fn'](fd, cx, cy, tail_only=True)
        else:
            spec['fn'](fd, cx + sway, cy)
            if bite:
                bite_marks(fd, cut_x())
        layer.alpha_composite(food)

    d = ImageDraw.Draw(layer)
    if fi in (14, 19, 24):
        for px, py in _CRUMB_POINTS:
            d.point([px, py], fill=(*spec['crumb'][:3], 180))
    sparkles(d, fi)
    return layer


# ── Encoding ─────────────────────────────────────────────────────────────────────
def encode_webm(frames):
    """List of 512x512 RGBA frames -> VP9 transparent WebM bytes."""
    with tempfile.TemporaryDirectory(prefix='octo_item_') as tmp:
        for i, f in enumerate(frames):
            f.save(os.path.join(tmp, f'frame_{i:03d}.png'))
        out = os.path.join(tmp, 'out.webm')
        subprocess.run([
            'ffmpeg', '-y', '-framerate', str(FPS), '-i', os.path.join(tmp, 'frame_%03d.png'),
            '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p', '-auto-alt-ref', '0',
            '-b:v', '500k', '-crf', '24', '-loop', '0', '-an', out,
        ], check=True, capture_output=True)
        with open(out, 'rb') as f:
            return f.read()


# ── Assembling the frames of an item ───────────────────────────────────────────────────────────
def alone_frames(item):
    """512x512 frames of the standalone item: food gets the sinking animation (SINK=True), toys are output directly."""
    frames = sinking_frames(item.alone) if item.SINK else [item.alone(fi) for fi in range(NFRAMES)]
    return [upscale(f) for f in frames]


def overlay_layers(item):
    """512x512 item overlay: returns NFRAMES fronts, or (back, front) (when the item goes behind the avatar)."""
    out = []
    for fi in range(NFRAMES):
        layer = item.overlay(fi)
        out.append(tuple(upscale(x) for x in layer) if isinstance(layer, tuple) else upscale(layer))
    return out


def compose(base, layer):
    """Composite the item layer onto the avatar base image. layer can be a single image (the whole layer covers the front of the avatar),
    or (back, front) (back goes behind the avatar, front covers the front)."""
    back, front = layer if isinstance(layer, tuple) else (None, layer)
    if base.size != front.size:
        base = base.resize(front.size)
    out = base
    if back is not None:
        out = Image.alpha_composite(back, out)
    return Image.alpha_composite(out, front)


def build_item_files(kind, base_frame_fn, base_frames_per_mood=12, verbose=True, wanted=None):
    """File-building flow shared by feeding ('feed') and play ('play'). The item list and file-name rules come from octo_items (IDS, LAYOUT).
    base_frame_fn(fi, mood) -> 512x512 RGBA: frame fi of that Agent's actual avatar.
    Returns {path relative to avatar/: webm bytes}. wanted: only generate these relative paths (used by the backfill script), None means all."""
    base_cache = {}

    def base_frames(mood):
        if mood not in base_cache:
            base_cache[mood] = [base_frame_fn(fi, mood).convert('RGBA') for fi in range(base_frames_per_mood)]
        return base_cache[mood]

    files = {}
    for item_id in octo_items.IDS[kind]:
        alone_rel = octo_items.item_rel(kind, item_id)
        overlay_rels = {mood: octo_items.overlay_rel(kind, item_id, mood) for mood in octo_items.MOODS}
        if wanted is not None and alone_rel not in wanted and not any(r in wanted for r in overlay_rels.values()):
            continue
        if verbose:
            print(f'  [{kind}] {item_id} generating...', end='', flush=True)
        item = octo_items.get(item_id)
        if wanted is None or alone_rel in wanted:
            files[alone_rel] = encode_webm(alone_frames(item))
        layers = None
        for mood in octo_items.MOODS:
            if wanted is not None and overlay_rels[mood] not in wanted:
                continue
            if layers is None:
                layers = overlay_layers(item)
            bases = base_frames(mood)
            composed = [compose(bases[fi % len(bases)], layer) for fi, layer in enumerate(layers)]
            files[overlay_rels[mood]] = encode_webm(composed)
        if verbose:
            print(' done')
    return files
