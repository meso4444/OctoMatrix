"""
珍珠奶茶:無蓋高玻璃杯,吸管;喝三口液面逐步下降到空杯
"""

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, canvas, sparkles

ID = 'drink'
KIND = 'food'
SINK = True   # 食物單體套下沉入電子海動畫


MILK    = (195, 145,  82, 255)   # milk tea brown
MILK_L  = (215, 172, 118, 255)   # surface highlight
PEARL   = ( 38,  22,  12, 255)   # tapioca pearls (dark brown)
STRAW   = ( 55, 195, 175, 255)   # teal straw (brand cyan)
WALL    = (248, 242, 230, 200)   # cup wall semi-transparent
ICE     = (210, 235, 245, 220)   # ice cube tint
GLASS   = (230, 245, 248, 140)   # clear glass tint
GLASS_H = (255, 255, 255, 160)   # glass highlight


def alone(fi):
    """C款：直筒高玻璃杯，無蓋，冰塊 + 底部珍珠 + 吸管上升氣泡動畫"""
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    # 直筒玻璃杯本體 — x 27-37 (10px寬), y 20-38 (18px高)
    d.rectangle([27, 20, 37, 38], fill=MILK)

    # 冰塊（杯子上半部）
    d.rectangle([28, 21, 31, 24], fill=ICE)
    d.rectangle([33, 22, 36, 25], fill=ICE)

    # 珍珠（杯底三顆）
    d.ellipse([28, 34, 31, 37], fill=PEARL)
    d.ellipse([31, 35, 34, 38], fill=PEARL)
    d.ellipse([34, 34, 37, 37], fill=PEARL)

    # 玻璃杯壁（半透明清玻璃感）
    d.line([27, 20, 27, 38], fill=GLASS,   width=1)
    d.line([37, 20, 37, 38], fill=GLASS,   width=1)
    d.line([27, 38, 37, 38], fill=GLASS,   width=1)

    # 左側反光亮線
    d.line([28, 21, 28, 37], fill=GLASS_H, width=1)

    # 杯口上緣
    d.line([27, 20, 37, 20], fill=WALL, width=1)

    # 奶茶液面高光
    d.line([28, 21, 36, 21], fill=MILK_L, width=1)

    # 吸管（品牌青綠色，細長）
    straw_x = 34
    d.rectangle([straw_x, 12, straw_x+1, 28], fill=STRAW)

    # 吸管內氣泡上升動畫
    bt = t % 1.0
    by = int(25 - bt * 12)
    if 13 <= by <= 25:
        d.point([straw_x, by], fill=(255, 255, 255, 130))

    return img


GLASS_W = (190, 225, 235, 160)
EAT_GLASS_H = (255, 255, 255, 170)
_DRINK_STATE = (
    ['full']       * 14 +   # 0-13  float-in + 欣賞
    ['two_thirds'] * 5  +   # 14-18 喝一口後
    ['one_third']  * 5  +   # 19-23 再喝一口
    ['empty']      * 6      # 24-29 喝完空杯
)
_LIQ_TOP = {'full': 23, 'two_thirds': 28, 'one_third': 32, 'empty': None}


def overlay(fi):
    state = _DRINK_STATE[fi]

    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── 飄入：杯子中心 y 從 10 → 48 ─────────────────────────────────────────
    # 到位後：straw_top=17+oy=35 對齊嘴巴；cup_top=22+18=40, cup_bot=38+18=56
    if fi <= 8:
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        cup_cy = int(10 + ease * 38)   # 10 → 48
    else:
        cup_cy = 48

    oy = cup_cy - 30   # y 偏移（到位後 oy=18）
    cx = 32

    # 到位後小晃動（frames 9-11）
    if   fi == 10: cx += 1
    elif fi == 11: cx -= 1

    # 縮小 ~30%：cup 寬 8px（原12），高 16px（原20）
    cup_l   = cx - 4           # 28
    cup_r   = cx + 4           # 36
    cup_top = 22 + oy
    cup_bot = 38 + oy
    cup_ib  = 37 + oy          # inner bottom

    # ── 奶茶液體 ─────────────────────────────────────────────────────────────
    liq_top_base = _LIQ_TOP[state]
    if liq_top_base is not None:
        liq_top = liq_top_base + oy
        if liq_top < cup_ib:
            d.rectangle([cup_l+1, liq_top, cup_r-1, cup_ib], fill=MILK)
            d.line([cup_l+1, liq_top, cup_r-1, liq_top], fill=MILK_L, width=1)

    # ── 珍珠（杯底三顆，液面降低後會露出） ──────────────────────────────────
    py = 34 + oy
    d.ellipse([cup_l+1, py,   cup_l+3, py+3], fill=PEARL)
    d.ellipse([cup_l+3, py+1, cup_l+5, py+4], fill=PEARL)
    d.ellipse([cup_l+5, py,   cup_l+7, py+3], fill=PEARL)

    # ── 冰塊（滿杯時可見） ────────────────────────────────────────────────────
    if state == 'full':
        d.rectangle([cup_l+1, cup_top+1, cup_l+3, cup_top+3], fill=ICE)
        d.rectangle([cup_l+4, cup_top+2, cup_l+6, cup_top+4], fill=ICE)

    # ── 杯壁（玻璃感輪廓） ────────────────────────────────────────────────────
    d.line([cup_l, cup_top, cup_l,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_r, cup_top, cup_r,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_l, cup_bot, cup_r,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_l, cup_top, cup_r,  cup_top], fill=GLASS_W, width=1)
    # 左側反光亮線
    d.line([cup_l+1, cup_top+1, cup_l+1, cup_bot-1], fill=EAT_GLASS_H, width=1)

    # ── 吸管 ──────────────────────────────────────────────────────────────────
    straw_x   = cx + 2   # 34
    straw_top = 17 + oy  # 17+18=35 → 對齊嘴巴，比 cup_top(22+18=40) 高出 5px
    if straw_top < cup_ib:
        d.line([straw_x, straw_top, straw_x, cup_ib], fill=STRAW, width=1)

    # 喝飲料時吸管內氣泡（frames 13, 18, 23）
    if fi in (13, 18, 23):
        by1 = 15 + oy
        by2 = 18 + oy
        if 0 <= by1 < BASE:
            d.point([straw_x, by1], fill=(255, 255, 255, 210))
        if 0 <= by2 < BASE:
            d.point([straw_x, by2], fill=(255, 255, 255, 140))

    # ── 喝下瞬間的奶茶小水滴（fi=14, 19） ──────────────────────────────────
    if fi in (14, 19):
        for drop_x, drop_dy in [(cup_r-1, -3), (cup_r+1, -4), (cup_r, -5)]:
            drop_y = cup_top + drop_dy
            if 0 <= drop_y < BASE and 0 <= drop_x < BASE:
                d.point([drop_x, drop_y], fill=(*MILK[:3], 150))

    # ── 金色星光（frames 25-29） ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
