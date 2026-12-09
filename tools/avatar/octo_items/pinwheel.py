"""
風車:四色葉片旋轉
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, GOLD_C, NFRAMES, PI, canvas

ID = 'pinwheel'
KIND = 'toy'
SINK = False   # 玩具單體直接輸出,不套下沉動畫


def alone(fi):
    """
    風車：
    - 竹棍：從 (32,58) 到 (32,42)，隨搖晃偏移 ±1px
    - 中心點：(32, 42)
    - 四片葉片（每片 90° 間隔），每片為小三角形，從中心延伸約 9px
    - 四色：紅、藍、黃、綠
    - 旋轉速度：1.2Hz
    - 中心金釘：3px 圓點
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    STICK   = (200, 170, 100, 255)
    STICK_D = (150, 120,  55, 255)
    CENTER  = (255, 215,  50, 255)

    BLADE_COLORS = [
        (218,  55,  55, 235),   # 紅
        (55,  120, 218, 235),   # 藍
        (245, 190,  30, 235),   # 黃
        (55,  185,  75, 235),   # 綠
    ]

    cx = 32
    cy = 42

    # 竹棍
    d.line([cx, 58, cx, cy], fill=STICK_D, width=3)
    d.line([cx + 1, 58, cx + 1, cy], fill=STICK, width=1)

    # 旋轉角度（1.2Hz）
    angle = t * 2 * PI * 1.2

    # 四片葉片
    R_OUTER = 9    # 葉片外端長度
    R_INNER = 1    # 葉片內根半徑
    BLADE_W = 5    # 葉片角半寬（弧度）

    for i, color in enumerate(BLADE_COLORS):
        base_angle = angle + i * (PI / 2)
        # 每片葉片為扇形三角：中心點 + 外端寬邊
        tip_a1 = base_angle + 0.45
        tip_a2 = base_angle + PI / 2 - 0.45

        p0x = cx + round(math.cos(base_angle) * R_INNER)
        p0y = cy + round(math.sin(base_angle) * R_INNER)
        p1x = cx + round(math.cos(tip_a1) * R_OUTER)
        p1y = cy + round(math.sin(tip_a1) * R_OUTER)
        p2x = cx + round(math.cos(tip_a2) * R_OUTER)
        p2y = cy + round(math.sin(tip_a2) * R_OUTER)

        pts = [(p0x, p0y), (p1x, p1y), (p2x, p2y)]
        # 確保座標在 canvas 範圍內
        if all(0 <= px <= BASE and 0 <= py <= BASE for px, py in pts):
            d.polygon(pts, fill=color)
        else:
            clipped = [
                (max(0, min(BASE, px)), max(0, min(BASE, py)))
                for px, py in pts
            ]
            d.polygon(clipped, fill=color)

    # 中心金釘
    d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=CENTER)

    return img


BLADE_COLORS = [
    (218,  55,  55, 230),
    ( 55, 120, 218, 230),
    (245, 190,  30, 230),
    ( 55, 185,  75, 230),
]


def draw_pinwheel(d, cx, cy, angle, size=7):
    """四色風車葉片＋木柄，以 (cx,cy) 為葉片中心，angle 為當前旋轉角度"""
    STICK   = (200, 170, 100, 255)
    STICK_D = (150, 120,  55, 255)
    # 木柄（從中心往下延伸）
    d.line([cx, cy, cx, cy + 10], fill=STICK_D, width=2)
    d.line([cx + 1, cy, cx + 1, cy + 10], fill=STICK, width=1)
    # 葉片
    for i, color in enumerate(BLADE_COLORS):
        base_a = angle + i * (PI / 2)
        tip_a1 = base_a + 0.45
        tip_a2 = base_a + PI / 2 - 0.45
        p0 = (cx + round(math.cos(base_a)), cy + round(math.sin(base_a)))
        p1 = (cx + round(math.cos(tip_a1) * size), cy + round(math.sin(tip_a1) * size))
        p2 = (cx + round(math.cos(tip_a2) * size), cy + round(math.sin(tip_a2) * size))
        pts = [p0, p1, p2]
        clipped = [(max(0, min(BASE-1, px)), max(0, min(BASE-1, py))) for px, py in pts]
        d.polygon(clipped, fill=color)
    # 中心金釘
    d.ellipse([cx-1, cy-1, cx+1, cy+1], fill=(255, 215, 50, 255))


def overlay(fi):
    t = fi / NFRAMES

    layer = canvas()
    d = ImageDraw.Draw(layer)

    wind_strength = min(1.0, fi / 7)

    # ── 風線（從左側吹入，3條高度交錯） ────────────────────────────────────────
    WIND_COLOR = (180, 210, 240, 160)
    wind_lines = [
        (18, 3),   # (y座標, 長度)
        (28, 5),
        (38, 4),
        (24, 3),
        (34, 4),
    ]
    for wy, wlen in wind_lines:
        # 風線從右往左飛過，以 t 和 y 錯開相位
        phase = (wy * 0.07 + t * 2.2) % 1.0
        wx_end = int(4 + phase * 68)
        wx_start = max(0, wx_end - wlen)
        wx_end   = min(BASE - 1, wx_end)
        alpha = int(WIND_COLOR[3] * wind_strength)
        if wx_start < wx_end and 0 <= wy < BASE:
            d.line([wx_start, wy, wx_end, wy],
                   fill=(*WIND_COLOR[:3], alpha), width=1)

    # ── 飄動小點（風沙感） ────────────────────────────────────────────────────
    DUST = (160, 200, 230, 120)
    dots = [(10, 15), (30, 10), (50, 22), (20, 35), (45, 12), (15, 42)]
    for dx, dy in dots:
        phase = (dx * 0.05 + dy * 0.03 + t * 1.8) % 1.0
        ddx = int(phase * 70)
        rx = (dx + ddx) % BASE
        if 0 <= rx < BASE and 0 <= dy < BASE:
            a = int(DUST[3] * wind_strength * math.sin(phase * PI))
            if a > 15:
                d.point([rx, dy], fill=(*DUST[:3], a))

    # ── 風車（固定在左上角，風從左往右吹所以擺左上） ──────────────────────────
    angle = t * 2 * PI * 2.5  # 旋轉速度 2.5Hz
    pcx, pcy = 14, 12
    draw_pinwheel(d, pcx, pcy, angle, size=7)

    # ── 金色星光（frames 24-29） ───────────────────────────────────────────────
    if fi >= 24:
        st = (fi - 24) / 5
        stars = [(20, 20), (40, 18), (32, 14), (14, 30), (44, 30)]
        for i, (sx, sy) in enumerate(stars):
            phase = (st + i * 0.22) % 1.0
            a = int(220 * math.sin(phase * PI))
            if a > 20:
                a = min(255, a)
                d.point([sx, sy], fill=(*GOLD_C[:3], a))
                for ddx, ddy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                    nx, ny = sx + ddx, sy + ddy
                    if 0 <= nx < BASE and 0 <= ny < BASE:
                        d.point([nx, ny], fill=(*GOLD_C[:3], a // 3))

    return layer
