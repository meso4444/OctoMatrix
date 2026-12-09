"""
Fries: fries in a paper carton; finished in three bites (two fries per bite), the carton is left
"""
import math

from PIL import Image, ImageDraw

from octo_item_engine import BASE, BITE, NFRAMES, PI, canvas, sparkles

ID = 'fries'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


POT   = (236, 190, 60, 255)
POT_L = (255, 226, 120, 255)
POT_D = (196, 148, 30, 255)
BOX   = (222, 56, 56, 255)
BOX_D = (168, 34, 40, 255)
BOX_W = (250, 236, 220, 255)
STICKS = [(-5, 7), (-3, 9), (-1, 6), (1, 9), (3, 7), (5, 8)]
EAT_ORDER = [[1, 3], [0, 4], [2, 5]]


def _draw_fries(d, cx, cy, gone=()):
    """cy is the top edge of the carton; gone is the indices of the fries already eaten"""
    for i, (ox, h) in enumerate(STICKS):
        if i in gone:
            continue
        x = cx + ox
        d.rectangle([x - 1, cy - h, x, cy + 1], fill=POT if i % 2 == 0 else POT_L)
        d.line([x, cy - h, x, cy + 1], fill=POT_D, width=1)
    d.polygon([(cx - 7, cy), (cx + 7, cy), (cx + 5, cy + 9), (cx - 5, cy + 9)], fill=BOX)
    d.line([cx - 7, cy, cx + 7, cy], fill=BOX_D, width=1)
    d.line([cx - 1, cy + 1, cx - 1, cy + 8], fill=BOX_W, width=1)
    d.line([cx + 1, cy + 1, cx + 1, cy + 8], fill=BOX_W, width=1)
    d.line([cx - 5, cy + 9, cx + 5, cy + 9], fill=BOX_D, width=1)


FS = 0.7   # overall scale (anchored at the bottom centre of the carton)


def draw_fries(layer, cx, cy, gone=()):
    """draw the shrunken fries on layer; the bottom centre of the carton (cx, cy+9) stays in place"""
    tmp = Image.new('RGBA', (BASE, BASE), (0, 0, 0, 0))
    _draw_fries(ImageDraw.Draw(tmp), 32, 32, gone)
    n = round(BASE * FS)
    tmp = tmp.resize((n, n), Image.NEAREST)
    ax, ay = round(32 * FS), round(41 * FS)            # bottom centre of the carton in the shrunken image
    layer.alpha_composite(tmp, (cx - ax, cy + 9 - ay))


def alone(fi):
    img = Image.new('RGBA', (BASE, BASE), (0, 0, 0, 0))
    sway = round(math.sin(fi / NFRAMES * 2 * PI * 2) * 1.2)
    draw_fries(img, 32 + sway, 28)
    return img


def overlay(fi):
    layer = canvas()
    cy = int(8 + (1 - (1 - min(fi / 8, 1)) ** 2) * 29) + 0 if fi <= 8 else 37
    cy += 2
    bite = BITE[fi]
    gone = {i for k in range(bite) for i in EAT_ORDER[k]}
    sway = {10: 1, 11: -1}.get(fi, 0)
    layer = Image.new('RGBA', (BASE, BASE), (0, 0, 0, 0))
    draw_fries(layer, 32 + sway, cy - 4, gone)
    layer.alpha_composite(layer)
    d = ImageDraw.Draw(layer)
    if fi in (14, 19, 24):
        for px, py in [(28, 33), (35, 32), (31, 30), (34, 36)]:
            d.point([px, py], fill=(*POT_D[:3], 180))
    sparkles(d, fi)
    return layer
