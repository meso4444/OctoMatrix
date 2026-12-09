"""
三色糰子:粉/白/綠三球一串,由粉球開始逐顆吃,留下竹棍
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, PI, canvas, sparkles

ID = 'dango'
KIND = 'food'
SINK = True   # 食物單體套下沉入電子海動畫


PINK   = (240, 148, 162, 255)   # 粉球（花見色）
PINK_L = (255, 198, 208, 255)   # 粉球高光
WHITE  = (250, 248, 240, 255)   # 白球（原味）
WHITE_L= (255, 255, 255, 255)   # 白球高光
GREEN  = (105, 168,  72, 255)   # 綠球（艾草）
GREEN_L= (150, 212, 108, 255)   # 綠球高光
STICK  = (198, 152,  72, 255)   # 竹棍
STICK_D= (152, 108,  38, 255)   # 竹棍暗面


def alone(fi):
    """
    三色糰子 v5：
    - 粉球（上）/ 白球（中）/ 綠球（下），球半徑 3px
    - 竹棍頂端藏進粉球，握把從球底延伸至 y=46（長端朝下）
    - 整串左右擺盪 sin(1.5Hz) ±1.5px
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    sway = round(math.sin(t * 2 * PI * 1.5) * 1.5)
    cx = 32 + sway

    # 竹棍（頂端藏進粉球內 y=23，握把尾端 y=46）
    d.line([(cx, 23), (cx, 46)], fill=STICK_D, width=2)
    d.line([(cx, 23), (cx, 46)], fill=STICK,   width=1)

    # 粉球（蓋住棍子頂端）
    d.ellipse([cx-3, 21, cx+3, 27], fill=PINK)
    d.ellipse([cx-2, 22, cx,   24], fill=PINK_L)

    # 白球（淡灰輪廓防消失）
    d.ellipse([cx-3, 28, cx+3, 34], fill=WHITE)
    d.ellipse([cx-2, 29, cx,   31], fill=WHITE_L)
    d.arc([cx-3, 28, cx+3, 34], start=0, end=360,
          fill=(210, 205, 195, 160), width=1)

    # 綠球
    d.ellipse([cx-3, 35, cx+3, 41], fill=GREEN)
    d.ellipse([cx-2, 36, cx,   38], fill=GREEN_L)

    return img


WHITE_D = (250, 248, 240, 255)
WHITE_O = (210, 205, 195, 160)
_DANGO_STATE = (
    ['three'] * 14 +   # 0-13  float-in + 欣賞
    ['two']   * 5  +   # 14-18 粉球被吃
    ['one']   * 5  +   # 19-23 白球被吃
    ['stick'] * 6      # 24-29 全吃完，stick only
)


def overlay(fi):
    state = _DANGO_STATE[fi]

    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── 糰子垂直位置（float-in）──────────────────────────────────────────────
    # 到位後：粉球(pink_cy=35)對齊嘴巴位置 → dango_cy=40
    if fi <= 8:
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        dango_cy = int(5 + ease * 35)   # 5 → 40
    else:
        dango_cy = 40

    cx = 32

    # 到位後小晃動（frames 9-11）
    if   fi == 10: cx += 1
    elif fi == 11: cx -= 1

    # 縮小30%：球半徑 2（原3），球心間距 5（原7）
    pink_cy  = dango_cy - 5
    white_cy = dango_cy
    green_cy = dango_cy + 5

    # 竹棍頂端（竹棒尖端的物理位置）：三球時藏在粉球內；球被吃掉後逐步露出
    # 竹棒尖端始終在 pink_cy - 2（粉球頂面位置）
    stick_tip = max(0, pink_cy - 2)
    if state == 'three':
        stick_top = max(0, pink_cy - 1)   # 藏在粉球頂部內
    else:
        stick_top = stick_tip              # 粉球被吃後露出竹棒尖端
    stick_bot = min(BASE - 1, dango_cy + 12)

    # ── 竹棍（先畫，讓球覆蓋） ────────────────────────────────────────────────
    d.line([(cx, stick_top), (cx, stick_bot)], fill=STICK_D, width=1)
    d.line([(cx, stick_top), (cx, stick_bot)], fill=STICK,   width=1)

    # ── 糰子球（由下往上畫，上方球覆蓋下方） ────────────────────────────────
    if state in ('three', 'two', 'one'):
        g0, g1 = green_cy - 2, green_cy + 2
        if g0 >= 0:
            d.ellipse([cx-2, g0, cx+2, g1], fill=GREEN)
            d.ellipse([cx-1, g0+1, cx, g0+2], fill=GREEN_L)

    if state in ('three', 'two'):
        w0, w1 = white_cy - 2, white_cy + 2
        if w0 >= 0:
            d.ellipse([cx-2, w0, cx+2, w1], fill=WHITE_D)
            d.arc([cx-2, w0, cx+2, w1], start=0, end=360, fill=WHITE_O, width=1)
            d.ellipse([cx-1, w0+1, cx, w0+2], fill=WHITE_L)

    if state == 'three':
        p0, p1 = pink_cy - 2, pink_cy + 2
        if p0 >= 0:
            d.ellipse([cx-2, p0, cx+2, p1], fill=PINK)
            d.ellipse([cx-1, p0+1, cx, p0+2], fill=PINK_L)

    # ── 咬下屑屑 ──────────────────────────────────────────────────────────────
    if fi == 14:
        py = dango_cy - 5
        for px, dy in [(30, -3), (34, -4), (31, -5), (33, -2)]:
            ny = py + dy
            if 0 <= ny < BASE:
                d.point([px, ny], fill=(*PINK[:3], 175))
    elif fi == 19:
        wy = dango_cy
        for px, dy in [(30, -2), (34, -3), (32, -4)]:
            ny = wy + dy
            if 0 <= ny < BASE:
                d.point([px, ny], fill=(*WHITE_O[:3], 180))
    elif fi == 24:
        gy = dango_cy + 5
        for px, dy in [(30, -2), (34, -3), (32, -4)]:
            ny = gy + dy
            if 0 <= ny < BASE:
                d.point([px, ny], fill=(*GREEN[:3], 175))

    # ── 金色星光（frames 25-29） ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
