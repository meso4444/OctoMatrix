"""
Pinwheel: four-colour blades rotating
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, GOLD_C, NFRAMES, PI, canvas

ID = 'pinwheel'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


def alone(fi):
    """
    Pinwheel:
    - bamboo stick: from (32,58) to (32,42), offset ±1px with the sway
    - centre point: (32, 42)
    - four blades (90° apart), each a small triangle extending about 9px from the centre
    - four colours: red, blue, yellow, green
    - rotation speed: 1.2Hz
    - golden pin in the centre: a 3px dot
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    STICK   = (200, 170, 100, 255)
    STICK_D = (150, 120,  55, 255)
    CENTER  = (255, 215,  50, 255)

    BLADE_COLORS = [
        (218,  55,  55, 235),   # red
        (55,  120, 218, 235),   # blue
        (245, 190,  30, 235),   # yellow
        (55,  185,  75, 235),   # green
    ]

    cx = 32
    cy = 42

    # bamboo stick
    d.line([cx, 58, cx, cy], fill=STICK_D, width=3)
    d.line([cx + 1, 58, cx + 1, cy], fill=STICK, width=1)

    # rotation angle (1.2Hz)
    angle = t * 2 * PI * 1.2

    # four blades
    R_OUTER = 9    # length of the outer end of the blade
    R_INNER = 1    # inner root radius of the blade
    BLADE_W = 5    # half-width angle of the blade (radians)

    for i, color in enumerate(BLADE_COLORS):
        base_angle = angle + i * (PI / 2)
        # each blade is a fan-shaped triangle: the centre point + the wide outer edge
        tip_a1 = base_angle + 0.45
        tip_a2 = base_angle + PI / 2 - 0.45

        p0x = cx + round(math.cos(base_angle) * R_INNER)
        p0y = cy + round(math.sin(base_angle) * R_INNER)
        p1x = cx + round(math.cos(tip_a1) * R_OUTER)
        p1y = cy + round(math.sin(tip_a1) * R_OUTER)
        p2x = cx + round(math.cos(tip_a2) * R_OUTER)
        p2y = cy + round(math.sin(tip_a2) * R_OUTER)

        pts = [(p0x, p0y), (p1x, p1y), (p2x, p2y)]
        # make sure the coordinates are within the canvas
        if all(0 <= px <= BASE and 0 <= py <= BASE for px, py in pts):
            d.polygon(pts, fill=color)
        else:
            clipped = [
                (max(0, min(BASE, px)), max(0, min(BASE, py)))
                for px, py in pts
            ]
            d.polygon(clipped, fill=color)

    # golden pin in the centre
    d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=CENTER)

    return img


BLADE_COLORS = [
    (218,  55,  55, 230),
    ( 55, 120, 218, 230),
    (245, 190,  30, 230),
    ( 55, 185,  75, 230),
]


def draw_pinwheel(d, cx, cy, angle, size=7):
    """Four-colour pinwheel blades + a wooden handle, with (cx,cy) as the centre of the blades and angle as the current rotation angle"""
    STICK   = (200, 170, 100, 255)
    STICK_D = (150, 120,  55, 255)
    # wooden handle (extending down from the centre)
    d.line([cx, cy, cx, cy + 10], fill=STICK_D, width=2)
    d.line([cx + 1, cy, cx + 1, cy + 10], fill=STICK, width=1)
    # blades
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
    # golden pin in the centre
    d.ellipse([cx-1, cy-1, cx+1, cy+1], fill=(255, 215, 50, 255))


def overlay(fi):
    t = fi / NFRAMES

    layer = canvas()
    d = ImageDraw.Draw(layer)

    wind_strength = min(1.0, fi / 7)

    # ── Wind lines (blowing in from the left, 3 lines at staggered heights) ────────────────────────────────────────
    WIND_COLOR = (180, 210, 240, 160)
    wind_lines = [
        (18, 3),   # (y coordinate, length)
        (28, 5),
        (38, 4),
        (24, 3),
        (34, 4),
    ]
    for wy, wlen in wind_lines:
        # the wind lines fly past from right to left, with phases staggered by t and y
        phase = (wy * 0.07 + t * 2.2) % 1.0
        wx_end = int(4 + phase * 68)
        wx_start = max(0, wx_end - wlen)
        wx_end   = min(BASE - 1, wx_end)
        alpha = int(WIND_COLOR[3] * wind_strength)
        if wx_start < wx_end and 0 <= wy < BASE:
            d.line([wx_start, wy, wx_end, wy],
                   fill=(*WIND_COLOR[:3], alpha), width=1)

    # ── Drifting small dots (a windblown-dust feel) ────────────────────────────────────────────────────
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

    # ── Pinwheel (fixed at the upper left; the wind blows from left to right, so it is placed at the upper left) ──────────────────────────
    angle = t * 2 * PI * 2.5  # rotation speed 2.5Hz
    pcx, pcy = 14, 12
    draw_pinwheel(d, pcx, pcy, angle, size=7)

    # ── Golden sparkles (frames 24-29) ───────────────────────────────────────────────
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
