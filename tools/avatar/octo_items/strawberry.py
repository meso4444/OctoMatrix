"""
Strawberry: the body is finished in three bites; the green calyx is never bitten and is left until the end
"""

from PIL import Image, ImageDraw

from octo_item_engine import BASE, bite_overlay, sway_frame

ID = 'strawberry'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


SB    = (224, 44, 62, 255)
SB_L  = (255, 120, 130, 255)
SB_D  = (170, 24, 44, 255)
SEEDY = (255, 226, 110, 255)
LEAF  = (60, 160, 70, 255)
LEAF_D = (36, 110, 50, 255)


def draw_strawberry(d, cx, cy, part='all'):
    """part: all the whole berry / rind only the green calyx (what is left over, never bitten) / flesh the red body (including the calyx; the bitten-off part has its calyx restored by the rind layer)"""
    if part in ('all', 'flesh'):
        d.ellipse([cx - 6, cy - 5, cx + 6, cy + 3], fill=SB)
        d.polygon([(cx - 5, cy + 1), (cx + 5, cy + 1), (cx + 1, cy + 7), (cx - 1, cy + 7)], fill=SB)
        d.line([cx - 5, cy - 2, cx - 5, cy], fill=SB_L, width=1)        # highlight on the left
        d.point([cx - 4, cy - 3], fill=SB_L)
        d.line([cx + 5, cy, cx + 1, cy + 6], fill=SB_D, width=1)        # dark side at the lower right
        for sx, sy in [(-3, -1), (1, -2), (4, -1), (-2, 2), (2, 2), (0, 5)]:   # seeds
            d.point([cx + sx, cy + sy], fill=SEEDY)
    top = cy - 5                                                        # green calyx (drawn in every part)
    d.polygon([(cx - 5, top + 1), (cx, top - 1), (cx + 5, top + 1), (cx + 2, top + 3), (cx - 2, top + 3)], fill=LEAF)
    d.line([cx - 3, top + 1, cx + 3, top + 1], fill=LEAF_D, width=1)
    d.line([cx, top - 1, cx, top - 3], fill=LEAF_D, width=1)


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


SPEC = dict(fn=scaled(draw_strawberry), crumb=SB, dy=1, left=-6, span=7, split=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
