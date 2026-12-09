"""
蘋果:三口吃光果肉,留下果核與梗葉;三口切口依實際可見果肉像素均分(27/29/29)
"""

from PIL import Image, ImageDraw

from octo_item_engine import BASE, bite_overlay, sway_frame

ID = 'apple'
KIND = 'food'
SINK = True   # 食物單體套下沉入電子海動畫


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
        d.line([cx, cy - 9, cx + 1, cy - 6], fill=STEM, width=1)       # 梗
        d.polygon([(cx + 1, cy - 8), (cx + 5, cy - 10), (cx + 6, cy - 7), (cx + 2, cy - 6)], fill=LEAF)   # 葉
    if part in ('all', 'flesh'):
        d.ellipse([cx - 7, cy - 6, cx + 7, cy + 7], fill=AP)
        d.line([cx - 5, cy - 3, cx - 5, cy + 1], fill=AP_L, width=1)
        d.point([cx - 4, cy - 4], fill=AP_L)
        d.line([cx + 6, cy, cx + 3, cy + 6], fill=AP_D, width=1)
        d.line([cx - 1, cy - 6, cx + 1, cy - 6], fill=AP_D, width=1)   # 頂部凹陷


FS = 0.75   # 整體縮放(以食物中心為錨點)


def scaled(fn):
    """先以原尺寸畫在暫存圖,再 NEAREST 縮小後貼回 d 所屬的圖,中心 (cx, cy) 不變"""
    def draw(d, cx, cy, **kw):
        tmp = Image.new('RGBA', (BASE, BASE), (0, 0, 0, 0))
        fn(ImageDraw.Draw(tmp), 32, 32, **kw)
        n = round(BASE * FS)
        tmp = tmp.resize((n, n), Image.NEAREST)
        d._image.alpha_composite(tmp, (cx - round(32 * FS), cy - round(32 * FS)))   # d._image:ImageDraw 所畫的那張圖
    return draw


SPEC = dict(fn=scaled(draw_apple), crumb=AP, dy=1, cuts=[-4, -1], split=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
