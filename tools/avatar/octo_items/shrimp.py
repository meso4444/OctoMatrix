"""
Fried shrimp: a golden crispy curved body + an orange-red tail; the body is eaten in three bites and the tail is left
"""
import math

from octo_item_engine import PI, bite_overlay, sway_frame

ID = 'shrimp'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


FRY    = (232, 165,  58, 255)
FRY_L  = (252, 208, 112, 255)
FRY_D  = (190, 122,  36, 255)
TAIL   = (228,  84,  48, 255)
TAIL_D = (178,  52,  30, 255)


def draw_shrimp(d, cx, cy, tail_only=False):
    pts = []
    for i in range(11):
        t = i / 10
        x = cx - 6 + 11 * t
        y = cy + 1 - 4 * math.sin(t * PI) + 2 * t
        pts.append((x, y, 3.0 - 1.1 * t))
    if not tail_only:
        for x, y, r in pts:
            d.ellipse([x - r, y - r, x + r, y + r], fill=FRY)
        for x, y, r in pts[2::3]:                       # shadow of the shrimp segments
            d.line([x + 1, y - r + 1, x + 1, y + r - 1], fill=FRY_D, width=1)
        for x, y, r in pts[1::2]:                       # crispy-coating highlight on the upper edge
            d.point([round(x - 1), round(y - r + 1)], fill=FRY_L)
        d.point([round(pts[0][0] - 1), round(pts[0][1] + 1)], fill=FRY_D)
    ex, ey, _ = pts[-1]
    ex, ey = round(ex), round(ey)
    d.polygon([(ex + 1, ey), (ex + 4, ey - 3), (ex + 5, ey), (ex + 4, ey + 3)], fill=TAIL)  # tail fan
    d.line([ex + 2, ey, ex + 4, ey - 1], fill=TAIL_D, width=1)
    d.line([ex + 2, ey, ex + 4, ey + 1], fill=TAIL_D, width=1)


SPEC = dict(fn=draw_shrimp, crumb=FRY_D, dy=2, left=-10, span=16, keep_tail=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
