"""
草莓:三口吃光果身,綠蒂全程不被咬、留到最後
"""

from PIL import Image, ImageDraw

from octo_item_engine import BASE, bite_overlay, sway_frame

ID = 'strawberry'
KIND = 'food'
SINK = True   # 食物單體套下沉入電子海動畫


SB    = (224, 44, 62, 255)
SB_L  = (255, 120, 130, 255)
SB_D  = (170, 24, 44, 255)
SEEDY = (255, 226, 110, 255)
LEAF  = (60, 160, 70, 255)
LEAF_D = (36, 110, 50, 255)


def draw_strawberry(d, cx, cy, part='all'):
    """part: all 整顆 / rind 只有綠蒂（吃剩、全程不被咬） / flesh 紅色果身（含蒂，被咬掉的部分由 rind 層補回綠蒂）"""
    if part in ('all', 'flesh'):
        d.ellipse([cx - 6, cy - 5, cx + 6, cy + 3], fill=SB)
        d.polygon([(cx - 5, cy + 1), (cx + 5, cy + 1), (cx + 1, cy + 7), (cx - 1, cy + 7)], fill=SB)
        d.line([cx - 5, cy - 2, cx - 5, cy], fill=SB_L, width=1)        # 左側高光
        d.point([cx - 4, cy - 3], fill=SB_L)
        d.line([cx + 5, cy, cx + 1, cy + 6], fill=SB_D, width=1)        # 右下暗面
        for sx, sy in [(-3, -1), (1, -2), (4, -1), (-2, 2), (2, 2), (0, 5)]:   # 籽
            d.point([cx + sx, cy + sy], fill=SEEDY)
    top = cy - 5                                                        # 綠蒂（所有 part 都畫）
    d.polygon([(cx - 5, top + 1), (cx, top - 1), (cx + 5, top + 1), (cx + 2, top + 3), (cx - 2, top + 3)], fill=LEAF)
    d.line([cx - 3, top + 1, cx + 3, top + 1], fill=LEAF_D, width=1)
    d.line([cx, top - 1, cx, top - 3], fill=LEAF_D, width=1)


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


SPEC = dict(fn=scaled(draw_strawberry), crumb=SB, dy=1, left=-6, span=7, split=True)

def alone(fi):
    return sway_frame(SPEC['fn'], fi)


def overlay(fi):
    return bite_overlay(SPEC, fi)
