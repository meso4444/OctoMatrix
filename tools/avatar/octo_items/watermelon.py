"""
Watermelon slice: a semicircular slice; only the flesh is eaten and the rind is left
"""

from octo_item_engine import bite_overlay, sway_frame

ID = 'watermelon'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


MG   = (52, 140, 66, 255)
MW   = (236, 244, 214, 255)
MR   = (240, 66, 82, 255)
MR_L = (255, 118, 128, 255)
SEED = (40, 28, 30, 255)


def draw_watermelon(d, cx, cy, part='all'):
    """part: all the whole slice / rind only the rind (green skin + white edge) / flesh only the red flesh (with seeds)
    radius 8: green skin 1px, white edge 2px (3px of rind in total), flesh radius 5"""
    top = cy - 4
    R = 8
    if part in ('all', 'rind'):
        d.pieslice([cx - R, top - R, cx + R, top + R], 0, 180, fill=MG)
        d.pieslice([cx - R + 1, top - R + 1, cx + R - 1, top + R - 1], 0, 180, fill=MW)
    if part == 'rind':
        d.pieslice([cx - 5, top - 5, cx + 5, top + 5], 0, 180, fill=(0, 0, 0, 0))
    if part in ('all', 'flesh'):
        d.pieslice([cx - 5, top - 5, cx + 5, top + 5], 0, 180, fill=MR)
        d.line([cx - 5, top, cx + 5, top], fill=MR_L, width=1)
        for sx, sy in [(-2, 2), (2, 2), (0, 4)]:
            d.point([cx + sx, top + sy], fill=SEED)
            d.point([cx + sx, top + sy + 1], fill=SEED) if sy < 4 else None


SPEC = dict(fn=draw_watermelon, crumb=MR, dy=0, left=-6, span=12, split=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
