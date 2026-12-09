"""
Paper plane: standalone, a paper plane flies; for the expressions the plane flies one circle around the top of the head, and is hidden by the avatar when it flies behind it
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, PI, canvas, sparkles

ID = 'paperplane'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


def shifted(img, dy):
    out = canvas(); out.paste(img, (0, dy)); return out


PAPER   = (252, 252, 255, 255)
PAPER_S = (205, 214, 232, 255)   # shaded fold of the fuselage
PAPER_F = (232, 237, 248, 255)   # fold of the tail
FOLD    = (150, 166, 200, 255)   # fold line
TRAIL   = (170, 205, 235, 255)


def alone(fi):
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES
    cx = 36
    cy = 32 + round(math.sin(t * 2 * PI) * 3)            # floats gently up and down
    pitch = math.sin(t * 2 * PI + 0.6) * 0.14            # slight rise and fall of the nose (radians)
    cs, sn = math.cos(pitch), math.sin(pitch)

    def P(x, y):                                          # rotate around (cx,cy)
        return (cx + round(x * cs - y * sn), cy + round(x * sn + y * cs))

    # trail dots behind (flowing to the left)
    for k in range(5):
        x = 4 + ((k * 7 - t * 14) % 35)
        y = cy + 3 + round(math.sin((x + t * 20) * 0.35) * 2)
        a = int(60 + 130 * (x - 4) / 35)
        d.point([round(x), y], fill=(*TRAIL[:3], a))
        d.point([round(x) + 1, y], fill=(*TRAIL[:3], a // 2))
    # wind lines
    for k, (wy, ph) in enumerate([(-11, 0.0), (11, 0.5)]):
        x = 58 - ((t + ph) % 1.0) * 52
        d.line([round(x), cy + wy, round(x) + 6, cy + wy], fill=(*TRAIL[:3], 150), width=1)

    d.polygon([P(-14, -9), P(-4, 1), P(-13, -2)], fill=PAPER_F)                   # fold of the tail
    d.polygon([P(16, 0), P(-14, -9), P(-4, 1)], fill=PAPER)                      # upper wing
    d.polygon([P(16, 0), P(-4, 1), P(-11, 8)], fill=PAPER_S)                     # folded lower fuselage
    d.line([P(16, 0), P(-4, 1)], fill=FOLD, width=1)                             # central fold line
    d.line([P(-4, 1), P(-14, -9)], fill=FOLD, width=1)
    d.line([P(-4, 1), P(-11, 8)], fill=FOLD, width=1)
    return shifted(img, 0)


OCX, OCY, RX, RY = 32, 22, 22, 13


def orbit(t):
    th = -PI / 2 + 2 * PI * t
    x, y = OCX + RX * math.cos(th), OCY + RY * math.sin(th)
    vx, vy = -RX * math.sin(th), RY * math.cos(th)
    return x, y, math.atan2(vy, vx)


def draw_mini_plane(d, x, y, heading):
    """Shrunken paper plane (fuselage about 11px long), rotated along its heading; when flying left it is flipped vertically to keep its back facing up"""
    flip = -1 if math.cos(heading) < 0 else 1
    cs, sn = math.cos(heading), math.sin(heading)
    def P(px, py):
        px, py = px * 0.55, py * 0.55 * flip
        return (round(x + px * cs - py * sn), round(y + px * sn + py * cs))
    d.polygon([P(-14, -9), P(-4, 1), P(-13, -2)], fill=PAPER_F)
    d.polygon([P(16, 0), P(-14, -9), P(-4, 1)], fill=PAPER, outline=FOLD)
    d.polygon([P(16, 0), P(-4, 1), P(-11, 8)], fill=PAPER_S, outline=FOLD)
    d.line([P(16, 0), P(-4, 1)], fill=FOLD, width=1)


def overlay(fi):
    """Returns (back, front): the plane and trail are in back (behind the avatar, so they are hidden when the plane flies behind it), front holds only the sparkles."""
    t = fi / NFRAMES
    back = canvas()
    d = ImageDraw.Draw(back)
    for k in range(1, 6):                                 # trail dots
        tx, ty, _ = orbit((t - k * 0.018) % 1.0)
        d.point([round(tx), round(ty)], fill=(*TRAIL[:3], 190 - k * 32))
    x, y, h = orbit(t)
    draw_mini_plane(d, x, y, h)
    front = canvas()
    sparkles(ImageDraw.Draw(front), fi)
    return back, front
