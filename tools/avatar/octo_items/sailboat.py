"""
Sailboat: rocks with the waves
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, PI, canvas, sparkles

ID = 'sailboat'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


def alone(fi):
    """
    Sailboat v2 (shrunken version):
    - hull: x=20-44 (24px wide), 6px high, hull_y=39
    - mast: 15px high (hull_y to hull_y-16)
    - white sail: right triangle, 12px wide (mx to mx+12)
    - red flag: a small triangle at the top of the mast
    - rocking: sin(0.7Hz) ±2px
    - ripple on the water: hull_y+7
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    HULL   = (168, 112,  52, 255)
    HULL_D = (118,  72,  24, 255)
    HULL_L = (205, 152,  82, 255)
    SAIL   = (245, 242, 228, 255)
    SAIL_SH= (210, 205, 185, 200)
    MAST   = (138,  88,  38, 255)
    FLAG   = (218,  62,  52, 255)
    WAVE   = (  0, 185, 205, 100)

    rock = round(math.sin(t * 2 * PI * 0.7) * 2)

    # hull (trapezoid)
    hull_y = 39
    d.polygon([(20+rock, hull_y), (44+rock, hull_y),
               (42+rock, hull_y+6), (22+rock, hull_y+6)], fill=HULL)
    d.line([20+rock, hull_y, 44+rock, hull_y], fill=HULL_L, width=1)
    d.line([22+rock, hull_y+6, 42+rock, hull_y+6], fill=HULL_D, width=1)

    # mast
    mx = 30 + rock
    d.line([mx, hull_y, mx, hull_y-16], fill=MAST, width=1)

    # white sail
    d.polygon([(mx, hull_y-16), (mx, hull_y-1), (mx+12, hull_y-8)], fill=SAIL)
    d.line([mx+1, hull_y-13, mx+8, hull_y-8], fill=SAIL_SH, width=1)

    # red flag (top of the mast)
    d.polygon([(mx, hull_y-16), (mx+5, hull_y-14), (mx, hull_y-12)], fill=FLAG)

    # ripple on the water
    for wx in range(16, 48, 3):
        wy = hull_y + 7 + round(math.sin(wx * 0.5 + t * 2*PI*2) * 1)
        d.point([wx, wy], fill=WAVE)

    return img


HULL    = (168, 112,  52, 255)
HULL_D  = (118,  72,  24, 255)
HULL_L  = (205, 152,  82, 255)
SAIL    = (245, 242, 228, 255)
SAIL_SH = (210, 205, 185, 200)
MAST    = (138,  88,  38, 255)
FLAG    = (218,  62,  52, 255)
WAVE    = (  0, 185, 205, 100)


def overlay(fi):

    layer = canvas()
    d = ImageDraw.Draw(layer)
    t = fi / NFRAMES

    # ── The sailboat slides in horizontally (sailing from the left into the centre of the frame) ──────────────────────────────────────
    # hull_cx: -12 (off-frame on the left) -> 32 (centre), hull_y fixed at 50 (hand position)
    hull_y = 50
    if fi <= 8:
        ft      = fi / 8
        ease    = 1 - (1 - ft) ** 2
        hull_cx = int(-12 + ease * 44)   # -12 → 32
        rock    = 0
    else:
        hull_cx = 32
        rock = round(math.sin(t * 2 * PI * 1.5) * 1)
        if   fi == 10: rock =  1
        elif fi == 11: rock = -1

    mx = hull_cx + rock

    # ── Water ripples (moving with the boat) ────────────────────────────────────────────────────
    wy = hull_y + 5
    for wx in range(mx - 10, mx + 14, 3):
        wy2 = wy + round(math.sin(wx * 0.5 + t * 2 * PI * 2) * 1)
        if 0 <= wx < BASE and 0 <= wy2 < BASE:
            d.point([wx, wy2], fill=WAVE)

    # ── Hull (trapezoid) ──────────────────────────────────────────────────────────
    hb = min(BASE - 1, hull_y + 4)
    d.polygon([
        (mx - 8, hull_y), (mx + 8, hull_y),
        (mx + 6, hb),     (mx - 6, hb)
    ], fill=HULL)
    d.line([mx-8, hull_y, mx+8, hull_y], fill=HULL_L, width=1)
    d.line([mx-6, hb,     mx+6, hb],     fill=HULL_D, width=1)

    # ── Mast ──────────────────────────────────────────────────────────────────
    mast_top = hull_y - 12
    mt = max(0, mast_top)
    d.line([mx, hull_y, mx, mt], fill=MAST, width=1)

    # ── White sail ──────────────────────────────────────────────────────────────────
    if mast_top >= 0:
        d.polygon([
            (mx, mast_top),
            (mx, hull_y - 1),
            (mx + 9, hull_y - 6)
        ], fill=SAIL)
        d.line([mx+1, mast_top+3, mx+6, hull_y-6], fill=SAIL_SH, width=1)

    # ── Red flag (top of the mast) ──────────────────────────────────────────────────────────
    if mast_top >= 0:
        d.polygon([
            (mx, mast_top),
            (mx + 4, mast_top + 2),
            (mx, mast_top + 4)
        ], fill=FLAG)

    # ── Golden sparkles (frames 25-29) ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
