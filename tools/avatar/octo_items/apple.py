"""
Apple: the flesh is finished in three bites, leaving the core and the stem and leaf; the three bite cuts split the actually visible flesh pixels evenly (27/29/29)
"""

from PIL import Image, ImageDraw

from octo_item_engine import BASE, bite_overlay, sway_frame

ID = 'apple'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


LEAF  = (60, 160, 70, 255)
AP    = (214, 38, 46, 255)
AP_L  = (255, 130, 130, 255)
AP_D  = (160, 24, 36, 255)
CORE  = (250, 236, 190, 255)
CORE_D = (190, 150, 90, 255)
STEM  = (110, 72, 36, 255)


def draw_apple(d, cx, cy, part='all'):
    if part in ('all', 'rind'):
        d.rectangle([cx - 3, cy - 5, cx + 3, cy + 5], fill=CORE)
        d.line([cx - 3, cy - 5, cx - 3, cy + 5], fill=CORE_D, width=1)
        d.line([cx + 3, cy - 5, cx + 3, cy + 5], fill=CORE_D, width=1)
        for sy in (-1, 2):
            d.point([cx, cy + sy], fill=STEM)
            d.point([cx, cy + sy + 1], fill=STEM)
        d.line([cx, cy - 9, cx + 1, cy - 6], fill=STEM, width=1)       # stem
        d.polygon([(cx + 1, cy - 8), (cx + 5, cy - 10), (cx + 6, cy - 7), (cx + 2, cy - 6)], fill=LEAF)   # leaf
    if part in ('all', 'flesh'):
        d.ellipse([cx - 7, cy - 6, cx + 7, cy + 7], fill=AP)
        d.line([cx - 5, cy - 3, cx - 5, cy + 1], fill=AP_L, width=1)
        d.point([cx - 4, cy - 4], fill=AP_L)
        d.line([cx + 6, cy, cx + 3, cy + 6], fill=AP_D, width=1)
        d.line([cx - 1, cy - 6, cx + 1, cy - 6], fill=AP_D, width=1)   # dent at the top


FS = 0.75   # overall scale (anchored at the centre of the food)


def scaled(fn):
    """draw at the original size on a temporary image, shrink with NEAREST and paste back onto the image d belongs to; the centre (cx, cy) stays the same"""
    def draw(d, cx, cy, **kw):
        tmp = Image.new('RGBA', (BASE, BASE), (0, 0, 0, 0))
        fn(ImageDraw.Draw(tmp), 32, 32, **kw)
        n = round(BASE * FS)
        tmp = tmp.resize((n, n), Image.NEAREST)
        d._image.alpha_composite(tmp, (cx - round(32 * FS), cy - round(32 * FS)))   # d._image: the image that ImageDraw draws on
    return draw


SPEC = dict(fn=scaled(draw_apple), crumb=AP, dy=1, cuts=[-4, -1], split=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
