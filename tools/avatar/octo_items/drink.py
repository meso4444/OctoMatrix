"""
Bubble tea: a tall glass without a lid, with a straw; three sips lower the liquid level step by step to an empty cup
"""

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, canvas, sparkles

ID = 'drink'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


MILK    = (195, 145,  82, 255)   # milk tea brown
MILK_L  = (215, 172, 118, 255)   # surface highlight
PEARL   = ( 38,  22,  12, 255)   # tapioca pearls (dark brown)
STRAW   = ( 55, 195, 175, 255)   # teal straw (brand cyan)
WALL    = (248, 242, 230, 200)   # cup wall semi-transparent
ICE     = (210, 235, 245, 220)   # ice cube tint
GLASS   = (230, 245, 248, 140)   # clear glass tint
GLASS_H = (255, 255, 255, 160)   # glass highlight


def alone(fi):
    """Style C: a straight tall glass, no lid, ice cubes + pearls at the bottom + a rising-bubbles animation in the straw"""
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    # straight glass body — x 27-37 (10px wide), y 20-38 (18px high)
    d.rectangle([27, 20, 37, 38], fill=MILK)

    # ice cubes (upper half of the cup)
    d.rectangle([28, 21, 31, 24], fill=ICE)
    d.rectangle([33, 22, 36, 25], fill=ICE)

    # pearls (three at the bottom of the cup)
    d.ellipse([28, 34, 31, 37], fill=PEARL)
    d.ellipse([31, 35, 34, 38], fill=PEARL)
    d.ellipse([34, 34, 37, 37], fill=PEARL)

    # glass wall (semi-transparent, clear-glass feel)
    d.line([27, 20, 27, 38], fill=GLASS,   width=1)
    d.line([37, 20, 37, 38], fill=GLASS,   width=1)
    d.line([27, 38, 37, 38], fill=GLASS,   width=1)

    # bright reflection line on the left
    d.line([28, 21, 28, 37], fill=GLASS_H, width=1)

    # top edge of the rim
    d.line([27, 20, 37, 20], fill=WALL, width=1)

    # highlight on the milk-tea surface
    d.line([28, 21, 36, 21], fill=MILK_L, width=1)

    # straw (teal green, long and thin)
    straw_x = 34
    d.rectangle([straw_x, 12, straw_x+1, 28], fill=STRAW)

    # animation of bubbles rising inside the straw
    bt = t % 1.0
    by = int(25 - bt * 12)
    if 13 <= by <= 25:
        d.point([straw_x, by], fill=(255, 255, 255, 130))

    return img


GLASS_W = (190, 225, 235, 160)
EAT_GLASS_H = (255, 255, 255, 170)
_DRINK_STATE = (
    ['full']       * 14 +   # 0-13  float-in + admiring
    ['two_thirds'] * 5  +   # 14-18 after the first sip
    ['one_third']  * 5  +   # 19-23 after another sip
    ['empty']      * 6      # 24-29 finished, empty cup
)
_LIQ_TOP = {'full': 23, 'two_thirds': 28, 'one_third': 32, 'empty': None}


def overlay(fi):
    state = _DRINK_STATE[fi]

    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── Floating in: cup centre y from 10 -> 48 ─────────────────────────────────────────
    # once in place: straw_top=17+oy=35 aligns with the mouth; cup_top=22+18=40, cup_bot=38+18=56
    if fi <= 8:
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        cup_cy = int(10 + ease * 38)   # 10 → 48
    else:
        cup_cy = 48

    oy = cup_cy - 30   # y offset (oy=18 once in place)
    cx = 32

    # small wobble after arriving (frames 9-11)
    if   fi == 10: cx += 1
    elif fi == 11: cx -= 1

    # shrunk by ~30%: cup 8px wide (was 12), 16px high (was 20)
    cup_l   = cx - 4           # 28
    cup_r   = cx + 4           # 36
    cup_top = 22 + oy
    cup_bot = 38 + oy
    cup_ib  = 37 + oy          # inner bottom

    # ── Milk-tea liquid ─────────────────────────────────────────────────────────────
    liq_top_base = _LIQ_TOP[state]
    if liq_top_base is not None:
        liq_top = liq_top_base + oy
        if liq_top < cup_ib:
            d.rectangle([cup_l+1, liq_top, cup_r-1, cup_ib], fill=MILK)
            d.line([cup_l+1, liq_top, cup_r-1, liq_top], fill=MILK_L, width=1)

    # ── Pearls (three at the bottom, revealed as the liquid level drops) ──────────────────────────────────
    py = 34 + oy
    d.ellipse([cup_l+1, py,   cup_l+3, py+3], fill=PEARL)
    d.ellipse([cup_l+3, py+1, cup_l+5, py+4], fill=PEARL)
    d.ellipse([cup_l+5, py,   cup_l+7, py+3], fill=PEARL)

    # ── Ice cubes (visible when the cup is full) ────────────────────────────────────────────────────
    if state == 'full':
        d.rectangle([cup_l+1, cup_top+1, cup_l+3, cup_top+3], fill=ICE)
        d.rectangle([cup_l+4, cup_top+2, cup_l+6, cup_top+4], fill=ICE)

    # ── Cup wall (glass-like outline) ────────────────────────────────────────────────────
    d.line([cup_l, cup_top, cup_l,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_r, cup_top, cup_r,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_l, cup_bot, cup_r,  cup_bot], fill=GLASS_W, width=1)
    d.line([cup_l, cup_top, cup_r,  cup_top], fill=GLASS_W, width=1)
    # bright reflection line on the left
    d.line([cup_l+1, cup_top+1, cup_l+1, cup_bot-1], fill=EAT_GLASS_H, width=1)

    # ── Straw ──────────────────────────────────────────────────────────────────
    straw_x   = cx + 2   # 34
    straw_top = 17 + oy  # 17+18=35 -> aligned with the mouth, 5px above cup_top(22+18=40)
    if straw_top < cup_ib:
        d.line([straw_x, straw_top, straw_x, cup_ib], fill=STRAW, width=1)

    # bubbles in the straw while drinking (frames 13, 18, 23)
    if fi in (13, 18, 23):
        by1 = 15 + oy
        by2 = 18 + oy
        if 0 <= by1 < BASE:
            d.point([straw_x, by1], fill=(255, 255, 255, 210))
        if 0 <= by2 < BASE:
            d.point([straw_x, by2], fill=(255, 255, 255, 140))

    # ── Small milk-tea droplets at the moment of sipping (fi=14, 19) ──────────────────────────────────
    if fi in (14, 19):
        for drop_x, drop_dy in [(cup_r-1, -3), (cup_r+1, -4), (cup_r, -5)]:
            drop_y = cup_top + drop_dy
            if 0 <= drop_y < BASE and 0 <= drop_x < BASE:
                d.point([drop_x, drop_y], fill=(*MILK[:3], 150))

    # ── Golden sparkles (frames 25-29) ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
