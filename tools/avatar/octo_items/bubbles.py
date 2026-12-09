"""
Bubble wand: the film breathes, bubbles float up
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, PI, canvas, sparkles

ID = 'bubbles'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


GOLD    = (255, 215, 75, 255)


def alone(fi):
    """
    Bubble wand:
    - wooden stick from (29,60) to (37,46), width=3
    - ring [32,39,42,48] (10×9px), with a breathing-film animation
    - 6 bubbles rise with different phases (x=22-44, radius 4-7px)
    - golden sparkle twinkling at the wand tip (r=5, 3 points rotating)
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    WAND_D = (120,  78, 30, 255)
    WAND_L = (175, 125, 60, 255)
    RING_C = (  0, 200, 220, 255)
    FILM   = (140, 235, 248, 130)
    BBL    = (  0, 210, 228, 155)
    BHL    = (200, 250, 255, 210)

    # stick
    d.line([29, 60, 37, 46], fill=WAND_D, width=3)
    d.line([30, 60, 38, 46], fill=WAND_L, width=1)

    # ring + film
    d.ellipse([32, 39, 42, 48], outline=RING_C, width=2)
    film_a = int(FILM[3] + math.sin(t * 2 * PI * 2.5) * 45)
    d.ellipse([33, 40, 41, 47], fill=(*FILM[:3], max(0, min(255, film_a))))

    # bubbles (6, different phases)
    BUBS = [(37, 7, 0.00), (25, 5, 0.28), (44, 6, 0.55),
            (31, 4, 0.18), (42, 5, 0.72), (22, 4, 0.45)]
    for bx, br, phase in BUBS:
        bt = (t + phase) % 1.0
        by = int(44 - bt * 42)
        wx = bx + round(math.sin(bt * PI * 3 + phase * 5) * 2)
        if bt < 0.12:
            alpha = int(bt / 0.12 * BBL[3])
        elif bt > 0.88:
            alpha = int((1 - bt) / 0.12 * BBL[3])
        else:
            alpha = BBL[3]
        alpha = max(0, alpha)
        bc = (*BBL[:3], alpha)
        hl = (*BHL[:3], min(255, alpha + 50))
        if 2 <= wx <= BASE-2 and 2 <= by <= BASE-2:
            d.arc([wx-br, by-br, wx+br, by+br], start=0, end=360, fill=bc)
            d.arc([wx-br+1, by-br+1, wx+br-1, by+br-1], start=0, end=360, fill=bc)
            hlx = wx + max(1, br//2); hly = by - max(1, br//2)
            if 0 <= hlx < BASE and 0 <= hly < BASE:
                d.point([hlx, hly], fill=hl)

    # golden sparkle at the wand tip (3 points rotating)
    tip_x, tip_y = 37, 46
    for i in range(3):
        a = t * 2 * PI + i * 2 * PI / 3
        sx = tip_x + round(math.cos(a) * 5)
        sy = tip_y + round(math.sin(a) * 4)
        if 0 <= sx < BASE and 0 <= sy < BASE:
            star_a = int(140 + math.sin(a * 2 + t * PI) * 80)
            d.point([sx, sy], fill=(*GOLD[:3], star_a))

    return img


BBL    = (  0, 210, 228, 155)
BHL    = (200, 250, 255, 210)
_BUBS = [
    (13, 2, 0.00), (21, 3, 0.20), (29, 2, 0.45),
    (39, 3, 0.65), (49, 2, 0.10), (16, 2, 0.82),
    (45, 2, 0.35), (25, 3, 0.55), (51, 2, 0.72),
    (33, 2, 0.28),
]


def overlay(fi):

    layer = canvas()
    d = ImageDraw.Draw(layer)
    t = fi / NFRAMES

    # fade-in effect: the bubbles gradually appear over the first 5 frames
    fade = min(1.0, fi / 5.0) if fi < 5 else 1.0

    # ── Bubbles (the owner blows bubbles towards the Octo, floating around it from all sides) ─────────────────────────
    for bx, br, phase in _BUBS:
        bt = (t + phase) % 1.0
        # a slight horizontal drift makes the bubbles look more natural
        bx_sw = bx + round(math.sin(bt * PI * 2 + phase * 5) * 2)
        # vertical: y=60 -> y=-10, drifting up through one full cycle
        by = 60 - int(bt * 70)

        # opacity: fade at entry/exit + global fade-in
        if bt < 0.10:
            alpha = int(bt / 0.10 * BBL[3])
        elif bt > 0.88:
            alpha = int((1 - bt) / 0.12 * BBL[3])
        else:
            alpha = BBL[3]
        alpha = int(alpha * fade)
        alpha = max(0, min(255, alpha))

        if alpha > 0 and 0 < bx_sw < BASE-1 and 0 < by < BASE-1:
            bc = (*BBL[:3], alpha)
            hl = (*BHL[:3], min(255, alpha + 60))
            d.arc([bx_sw-br, by-br, bx_sw+br, by+br], start=0, end=360, fill=bc)
            if br > 1:
                d.arc([bx_sw-br+1, by-br+1, bx_sw+br-1, by+br-1],
                      start=0, end=360, fill=bc)
            hlx = bx_sw + max(1, br//2)
            hly = by - max(1, br//2)
            if 0 <= hlx < BASE and 0 <= hly < BASE:
                d.point([hlx, hly], fill=hl)

    # ── Golden sparkles (frames 25-29) ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
