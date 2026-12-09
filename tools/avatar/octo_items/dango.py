"""
Three-colour dango: pink/white/green balls on one skewer, eaten one by one starting with the pink ball, leaving the bamboo stick
"""
import math

from PIL import ImageDraw

from octo_item_engine import BASE, NFRAMES, PI, canvas, sparkles

ID = 'dango'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


PINK   = (240, 148, 162, 255)   # pink ball (hanami colour)
PINK_L = (255, 198, 208, 255)   # pink ball highlight
WHITE  = (250, 248, 240, 255)   # white ball (plain)
WHITE_L= (255, 255, 255, 255)   # white ball highlight
GREEN  = (105, 168,  72, 255)   # green ball (mugwort)
GREEN_L= (150, 212, 108, 255)   # green ball highlight
STICK  = (198, 152,  72, 255)   # bamboo stick
STICK_D= (152, 108,  38, 255)   # dark side of the bamboo stick


def alone(fi):
    """
    Three-colour dango v5:
    - pink ball (top) / white ball (middle) / green ball (bottom), ball radius 3px
    - the top of the bamboo stick is hidden inside the pink ball, the handle extends from the bottom of the balls to y=46 (long end pointing down)
    - the whole skewer swings left and right sin(1.5Hz) ±1.5px
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    sway = round(math.sin(t * 2 * PI * 1.5) * 1.5)
    cx = 32 + sway

    # bamboo stick (top hidden inside the pink ball at y=23, end of the handle at y=46)
    d.line([(cx, 23), (cx, 46)], fill=STICK_D, width=2)
    d.line([(cx, 23), (cx, 46)], fill=STICK,   width=1)

    # pink ball (covers the top of the stick)
    d.ellipse([cx-3, 21, cx+3, 27], fill=PINK)
    d.ellipse([cx-2, 22, cx,   24], fill=PINK_L)

    # white ball (light-grey outline so it does not vanish)
    d.ellipse([cx-3, 28, cx+3, 34], fill=WHITE)
    d.ellipse([cx-2, 29, cx,   31], fill=WHITE_L)
    d.arc([cx-3, 28, cx+3, 34], start=0, end=360,
          fill=(210, 205, 195, 160), width=1)

    # green ball
    d.ellipse([cx-3, 35, cx+3, 41], fill=GREEN)
    d.ellipse([cx-2, 36, cx,   38], fill=GREEN_L)

    return img


WHITE_D = (250, 248, 240, 255)
WHITE_O = (210, 205, 195, 160)
_DANGO_STATE = (
    ['three'] * 14 +   # 0-13  float-in + admiring
    ['two']   * 5  +   # 14-18 pink ball eaten
    ['one']   * 5  +   # 19-23 white ball eaten
    ['stick'] * 6      # 24-29 all eaten, stick only
)


def overlay(fi):
    state = _DANGO_STATE[fi]

    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── Vertical position of the dango (float-in) ──────────────────────────────────────────────
    # once in place: the pink ball (pink_cy=35) aligns with the mouth -> dango_cy=40
    if fi <= 8:
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        dango_cy = int(5 + ease * 35)   # 5 → 40
    else:
        dango_cy = 40

    cx = 32

    # small wobble after arriving (frames 9-11)
    if   fi == 10: cx += 1
    elif fi == 11: cx -= 1

    # shrunk by 30%: ball radius 2 (was 3), spacing between ball centres 5 (was 7)
    pink_cy  = dango_cy - 5
    white_cy = dango_cy
    green_cy = dango_cy + 5

    # top of the bamboo stick (physical position of the tip): hidden in the pink ball while there are three balls; gradually revealed as balls are eaten
    # the tip of the stick is always at pink_cy - 2 (the top surface of the pink ball)
    stick_tip = max(0, pink_cy - 2)
    if state == 'three':
        stick_top = max(0, pink_cy - 1)   # hidden inside the top of the pink ball
    else:
        stick_top = stick_tip              # the tip of the stick is revealed once the pink ball is eaten
    stick_bot = min(BASE - 1, dango_cy + 12)

    # ── Bamboo stick (drawn first so the balls cover it) ────────────────────────────────────────────────
    d.line([(cx, stick_top), (cx, stick_bot)], fill=STICK_D, width=1)
    d.line([(cx, stick_top), (cx, stick_bot)], fill=STICK,   width=1)

    # ── Dango balls (drawn from bottom to top, upper balls cover lower ones) ────────────────────────────────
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

    # ── Bitten-off crumbs ──────────────────────────────────────────────────────────────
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

    # ── Golden sparkles (frames 25-29) ──────────────────────────────────────────────
    sparkles(d, fi)

    return layer
