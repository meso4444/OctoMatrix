"""
Pudding: wobbles like jelly with two irregular frequencies; when eaten the caramel cap goes first and the pudding shrinks bite by bite
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, PI, canvas, sparkles

ID = 'pudding'
KIND = 'food'
SINK = True   # standalone food gets the sinking-into-the-electronic-sea animation


PURIN   = (248, 210,  88, 255)   # pudding golden yellow
PURIN_L = (255, 232, 132, 255)   # highlight
PURIN_D = (210, 165,  52, 255)   # shadow on the dark side
CARAMEL = (172,  88,  16, 255)   # caramel cap


def alone(fi):
    """
    Organic wobble from two superimposed frequencies:
      sway = sin(t * 2π * 1.4) * 0.7 + sin(t * 2π * 3.3) * 0.3
    the top sways ±2px while the bottom is almost fixed at ±0-1px -> a natural jelly-deformation feel
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    cx, cy = 32, 35
    tw  = 5    # half-width at the top
    bw  = 9    # half-width at the bottom
    top_y = cy - 7
    bot_y = cy + 6

    # two superimposed frequencies: organic wobble (not regular)
    sway_raw = (math.sin(t * 2 * PI * 1.4) * 0.7
              + math.sin(t * 2 * PI * 3.3) * 0.3)
    top_sway = round(sway_raw * 2)    # the top sways left and right ±2px
    bot_sway = round(sway_raw * 0.5)  # the bottom hardly moves ±0-1px

    # trapezoid body of the pudding
    d.polygon([(cx - tw + top_sway, top_y), (cx + tw + top_sway, top_y),
               (cx + bw + bot_sway, bot_y), (cx - bw + bot_sway, bot_y)], fill=PURIN)

    # shadow on the dark right side
    d.polygon([(cx + top_sway,      top_y), (cx + tw + top_sway, top_y),
               (cx + bw + bot_sway, bot_y), (cx + bot_sway,      bot_y)], fill=PURIN_D)

    # caramel cap (sways along)
    d.rectangle([cx - tw + top_sway, top_y,
                 cx + tw + top_sway, top_y + 3], fill=CARAMEL)

    # highlight in the upper-left corner (subtle)
    d.rectangle([cx - tw + top_sway, top_y,
                 cx - tw + top_sway + 3, top_y + 2], fill=(*PURIN_L[:3], 160))

    return img


_PURIN_STATE = (
    ['full']       * 14 +  # 0-13  whole (including the eyes-closed frames of the first bite)
    ['two_thirds'] * 5  +  # 14-18 two thirds left
    ['one_third']  * 5  +  # 19-23 one third left
    ['gone']       * 6     # 24-29 finished
)


def overlay(fi):
    state = _PURIN_STATE[fi]

    # generate the Octo base (each frame uses its matching expression)
    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── Vertical position of the pudding ──────────────────────────────────────────────────────────
    if fi <= 8:
        # ease-out descent: pd_cy goes from 8 (top of the frame) -> 37 (slightly below the mouth)
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        pd_cy = int(8 + ease * 29)
    else:
        pd_cy = 37

    pd_cx = 32

    # ── Size of the pudding ──────────────────────────────────────────────────────────────
    if   state == 'full':
        top_y = pd_cy - 6; bot_y = pd_cy + 6; tw = 5; bw = 8; has_caramel = True
    elif state == 'two_thirds':
        # after the first bite: the caramel cap is eaten + the top 4px disappear, tw is interpolated at 1/3 of the height of the full trapezoid y=27-39
        # fraction=(31-27)/(39-27)=1/3, tw_interp=5+1/3*3=6
        top_y = pd_cy - 2; bot_y = pd_cy + 6; tw = 6; bw = 8
        has_caramel = False
    elif state == 'one_third':
        # after the second bite: another 4px eaten, fraction=2/3, tw_interp=5+2/3*3=7
        top_y = pd_cy + 2; bot_y = pd_cy + 6; tw = 7; bw = 8
        has_caramel = False
    else:
        tw = bw = 0; has_caramel = False

    # ── Drawing the pudding ──────────────────────────────────────────────────────────────
    if tw > 0 and top_y < bot_y:
        # small wobble after arriving (frames 9-11): right -> left -> back to centre
        if   fi == 10: top_sway =  1
        elif fi == 11: top_sway = -1
        else:          top_sway =  0
        bot_sway = 0

        top_y_d = max(0, top_y)   # make sure it does not go beyond the top of the canvas

        # trapezoid body
        d.polygon([
            (pd_cx - tw + top_sway, top_y_d),
            (pd_cx + tw + top_sway, top_y_d),
            (pd_cx + bw + bot_sway, bot_y),
            (pd_cx - bw + bot_sway, bot_y),
        ], fill=PURIN)

        # shadow on the dark right side
        d.polygon([
            (pd_cx      + top_sway, top_y_d),
            (pd_cx + tw + top_sway, top_y_d),
            (pd_cx + bw + bot_sway, bot_y),
            (pd_cx      + bot_sway, bot_y),
        ], fill=PURIN_D)

        if top_y >= 0:
            if has_caramel:
                # caramel cap (full state only)
                d.rectangle([
                    pd_cx - tw + top_sway, top_y,
                    pd_cx + tw + top_sway, top_y + 3,
                ], fill=CARAMEL)
            else:
                # after the caramel is eaten, the highlight on the top of the pudding is revealed
                if bot_y - top_y > 2:
                    d.rectangle([
                        pd_cx - tw + top_sway,     top_y,
                        pd_cx - tw + top_sway + 2, top_y + 1,
                    ], fill=(*PURIN_L[:3], 200))

    # ── Bitten-off crumbs (first frame after each time the eyes open) ────────────────────────────────────────
    # fi=14: caramel crumbs (coffee brown) gathered where the caramel cap was
    # fi=19: pudding crumbs (golden yellow) on the new top surface
    if fi == 14:
        for cx, cy in [(28, 32), (35, 30), (31, 29), (34, 33)]:
            d.point([cx, cy], fill=(*CARAMEL[:3], 175))
    elif fi == 19:
        for cx, cy in [(29, 35), (35, 34), (32, 33)]:
            d.point([cx, cy], fill=(*PURIN_D[:3], 160))

    # ── Golden sparkles (frames 25-29, satisfied phase) ──────────────────────────────────────
    sparkles(d, fi)

    return layer
