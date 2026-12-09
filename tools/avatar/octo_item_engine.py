"""
octo_item_engine.py — 餵食/玩耍物件共用引擎

所有物件(octo_items/ 底下的標準模組)共用的東西只在這裡寫一次:
  - 畫布常數、放大、VP9 透明 WebM 編碼
  - 食物單體的「下沉入電子海」動畫
  - 表情時間軸(0-23 happy、24-29 love)、下落緩動、咬屑、金色星光
  - 食物的「三口吃法」(bite_overlay)
  - 把物件組成 webm 檔案(build_item_files,餵食與玩耍共用;清單與檔名規則讀 octo_items)

物件模組只提供畫法與參數,介面見 octo_items/__init__.py。物件模組不畫章魚:
疊加層(overlay)回傳純物件圖層,由這裡疊到使用者實際的 avatar 上。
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

# 表情時間軸:0-23 happy 笑眼,24-29 love 愛心眼
MOODS = ['happy'] * 24 + ['love'] * 6
# 食物咬的進度:0 完整 / 1 剩 2/3 / 2 剩 1/3 / 3 吃完(第 14、19、24 幀換口)
BITE = [0] * 14 + [1] * 5 + [2] * 5 + [3] * 6


def canvas():
    return Image.new('RGBA', (BASE, BASE), TRANS)


def upscale(img):
    return img.resize((OUT_SZ, OUT_SZ), Image.NEAREST).convert('RGBA')


# ── 食物單體:下沉入電子海 ───────────────────────────────────────────────────
def _paste_shifted(bg, src, y_shift):
    src_top = max(0, -y_shift)
    dst_top = max(0, y_shift)
    height = min(BASE - src_top, BASE - dst_top)
    if height <= 0:
        return
    crop = src.crop((0, src_top, BASE, src_top + height))
    bg.alpha_composite(crop, dest=(0, dst_top))


def sinking_frames(draw_fn):
    """物件由上方(-10)入水、沉到底(+74),30 幀;draw_fn(fi) 回傳 64x64 物件層。"""
    frames = []
    for fi in range(NFRAMES):
        t = fi / NFRAMES
        cy = int(-10 + t * 84)
        y_shift = cy - 32

        bg = canvas()
        d = ImageDraw.Draw(bg)

        glow_start = 36                                   # 深海漸層
        for wy in range(glow_start, BASE):
            wa = int((wy - glow_start) / (BASE - glow_start) * 72)
            d.line([0, wy, BASE - 1, wy], fill=(0, 45, 110, wa))

        if -8 <= cy <= 18:                                # 入水漣漪
            rp = (cy + 8) / 26
            rr = max(1, int(rp * 11))
            ra = int((1 - rp * 0.9) * 155)
            ry = max(1, min(BASE - 2, cy + 10))
            if ra > 20:
                d.ellipse([32 - rr * 2, ry - rr // 2, 32 + rr * 2, ry + rr // 2],
                          outline=(0, 210, 232, ra), width=1)

        for b in range(5):                                # 上升氣泡
            bph = (t + b * 0.2) % 1.0
            bx = 8 + b * 12
            by = int(58 - bph * 72)
            if 0 <= by < BASE:
                ba = int(70 + math.sin(bph * PI) * 55)
                d.ellipse([bx - 1, by - 1, bx + 1, by + 1], outline=(0, 200, 228, ba))

        _paste_shifted(bg, draw_fn(fi), y_shift)
        frames.append(bg)
    return frames


# ── 吃/玩動畫共用小工具 ──────────────────────────────────────────────────────
def fall(fi, start, delta):
    """物件由 start 緩降(ease-out,前 9 幀)到 start+delta 後停住,回傳 y。"""
    if fi <= 8:
        ft = fi / 8
        return int(start + (1 - (1 - ft) ** 2) * delta)
    return start + delta


def sparkles(d, fi):
    """滿足段(25-29 幀)的金色星光。"""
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
    """食物單體:fn(d, cx, cy) 畫在畫面中央,左右輕微擺動(±1px)。"""
    img = canvas()
    sway = round(math.sin(fi / NFRAMES * 2 * PI * 2) * 1.2)
    fn(ImageDraw.Draw(img), 32 + sway, 32)
    return img


_CRUMB_POINTS = [(28, 33), (35, 32), (31, 30), (34, 36)]    # 咬下屑屑的位置(第 14、19、24 幀),顏色由 spec['crumb'] 決定


def bite_overlay(spec, fi):
    """食物「三口吃完」的疊加層(不含章魚)。
    spec: fn 畫食物 fn(d, cx, cy, **part) / dy 垂直微調 / crumb 咬屑色 /
          left、span 三口切口(左緣偏移、可咬寬度,平均切三口)或 cuts 兩個切口 x 偏移 /
          split 為 True:只吃果肉、果皮(rind)留著 / keep_tail 為 True:吃完仍留蝦尾。"""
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
        for oy in (-3, -1, 1, 3):                         # 咬痕鋸齒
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


# ── 編碼 ─────────────────────────────────────────────────────────────────────
def encode_webm(frames):
    """512x512 RGBA 影格清單 → VP9 透明 WebM bytes。"""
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


# ── 組成物件的影格 ───────────────────────────────────────────────────────────
def alone_frames(item):
    """物件單體 512x512 影格:食物套下沉動畫(SINK=True),玩具直接輸出。"""
    frames = sinking_frames(item.alone) if item.SINK else [item.alone(fi) for fi in range(NFRAMES)]
    return [upscale(f) for f in frames]


def overlay_layers(item):
    """物件疊加層 512x512:回傳 NFRAMES 個 front,或 (back, front)(物件會繞到 avatar 後方時)。"""
    out = []
    for fi in range(NFRAMES):
        layer = item.overlay(fi)
        out.append(tuple(upscale(x) for x in layer) if isinstance(layer, tuple) else upscale(layer))
    return out


def compose(base, layer):
    """把物件層疊到 avatar 底圖上。layer 可為單張(整層蓋在 avatar 前面),
    或 (back, front)(back 墊在 avatar 後面、front 蓋在前面)。"""
    back, front = layer if isinstance(layer, tuple) else (None, layer)
    if base.size != front.size:
        base = base.resize(front.size)
    out = base
    if back is not None:
        out = Image.alpha_composite(back, out)
    return Image.alpha_composite(out, front)


def build_item_files(kind, base_frame_fn, base_frames_per_mood=12, verbose=True, wanted=None):
    """餵食('feed')與玩耍('play')共用的建檔流程。物件清單與檔名規則來自 octo_items(IDS、LAYOUT)。
    base_frame_fn(fi, mood) -> 512x512 RGBA:該 Agent 實際 avatar 的第 fi 幀。
    回傳 {相對 avatar/ 的路徑: webm bytes}。wanted:只生成這些相對路徑(補齊腳本用),None 為全部。"""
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
