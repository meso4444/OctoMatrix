"""
Toy train: standalone, a train drives past; for the expressions the train drives past in front of the frame from left to right
"""
import math

from PIL import ImageDraw

from octo_item_engine import GOLD_C, NFRAMES, PI, canvas, sparkles

ID = 'train'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


def shifted(img, dy):
    out = canvas(); out.paste(img, (0, dy)); return out


RED, RED_D = (214, 62, 56, 255), (166, 40, 40, 255)
BLUE, BLUE_L = (70, 130, 212, 255), (122, 176, 242, 255)
YEL, YEL_L = (246, 192, 44, 255), (255, 224, 110, 255)
DARK  = (62, 64, 76, 255)
GRAY  = (236, 236, 242, 255)
RAIL  = (120, 124, 138, 255)
TIE   = (150, 108, 64, 255)
WIN   = (196, 230, 250, 255)


class SD:
    """Scaling drawing proxy: takes the original design coordinate (32,45) (centre of the body, rail surface) as the pivot, scales by S and moves it to (ox,oy)"""
    def __init__(self, d, ox=32, oy=45, S=1.0):
        self.d, self.ox, self.oy, self.S = d, ox, oy, S
    def _x(self, x): return self.ox + round((x - 32) * self.S)
    def _y(self, y): return self.oy + round((y - 45) * self.S)
    def _pt(self, p): return (self._x(p[0]), self._y(p[1]))
    def rectangle(self, b, fill=None):
        x0, y0, x1, y1 = self._x(b[0]), self._y(b[1]), self._x(b[2]), self._y(b[3])
        self.d.rectangle([x0, y0, max(x0, x1), max(y0, y1)], fill=fill)
    def ellipse(self, b, fill=None):
        x0, y0, x1, y1 = self._x(b[0]), self._y(b[1]), self._x(b[2]), self._y(b[3])
        self.d.ellipse([x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)], fill=fill)
    def line(self, pts, fill=None, width=1):
        self.d.line([self._x(pts[0]), self._y(pts[1]), self._x(pts[2]), self._y(pts[3])], fill=fill, width=width)
    def point(self, p, fill=None):
        self.d.point(self._pt(p), fill=fill)


def wheel(d, x, y, r, angle):
    d.ellipse([x - r, y - r, x + r, y + r], fill=DARK)
    sx, sy = x + round(math.cos(angle) * (r - 1)), y + round(math.sin(angle) * (r - 1))
    d.line([x, y, sx, sy], fill=GRAY, width=1)
    d.point([x, y], fill=GOLD_HUB)


GOLD_HUB = (255, 215, 80, 255)


def draw_train(d, t, ox=32, oy=45, S=1.0, smoke=True):
    """Draw the train (without the rails). t is the animation phase from 0-1; (ox,oy) is the position of the body centre and rail surface; S is the scale."""
    sd = SD(d, ox, oy, S)
    b = -1 if math.sin(t * 2 * PI * 3) > 0.4 else 0   # the body bounces lightly
    ang = t * 2 * PI * 2                              # the wheels turn 2 times every 3 seconds

    if smoke:                                          # smoke (drifts up and to the left, fading out)
        for k in range(3):
            p = (t + k / 3) % 1.0
            sx = sd._x(53) - p * 15 * S + math.sin(p * 6 + k) * 1.5 * S
            sy = sd._y(22 + b) - p * 16 * S
            r = (1 + p * 2.2) * max(S, 0.6)
            a = int(215 * (1 - p))
            d.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(*GRAY[:3], a))

    sd.line([18, 36 + b, 20, 36 + b], fill=DARK)
    sd.line([34, 36 + b, 36, 36 + b], fill=DARK)
    sd.rectangle([4, 30 + b, 18, 38 + b], fill=BLUE)
    sd.rectangle([4, 30 + b, 18, 31 + b], fill=BLUE_L)
    sd.rectangle([7, 33 + b, 10, 35 + b], fill=WIN); sd.rectangle([12, 33 + b, 15, 35 + b], fill=WIN)
    sd.rectangle([20, 30 + b, 34, 38 + b], fill=YEL)
    sd.rectangle([20, 30 + b, 34, 31 + b], fill=YEL_L)
    sd.rectangle([23, 33 + b, 26, 35 + b], fill=WIN); sd.rectangle([28, 33 + b, 31, 35 + b], fill=WIN)
    sd.rectangle([42, 29 + b, 58, 38 + b], fill=RED)
    sd.line([42, 37 + b, 58, 37 + b], fill=RED_D)
    sd.line([50, 29 + b, 50, 38 + b], fill=GOLD_HUB)
    sd.rectangle([36, 24 + b, 46, 38 + b], fill=RED_D)
    sd.rectangle([38, 26 + b, 43, 30 + b], fill=WIN)
    sd.rectangle([35, 22 + b, 47, 23 + b], fill=DARK)
    sd.rectangle([52, 24 + b, 55, 28 + b], fill=DARK)
    sd.rectangle([51, 23 + b, 56, 23 + b], fill=DARK)
    sd.rectangle([58, 31 + b, 59, 33 + b], fill=(255, 238, 120, 255))
    for x in (8, 15, 24, 31):
        wheel(sd, x, 41, 2, ang)
    for x in (41, 53):
        wheel(sd, x, 41, 3, ang)


TRAIN_SCALE = 0.7


def alone(fi):
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES
    # rails and sleepers flowing backwards (the rails are not scaled)
    d.line([0, 45, 63, 45], fill=RAIL, width=1)
    d.line([0, 46, 63, 46], fill=(*RAIL[:3], 150), width=1)
    for k in range(-1, 12):
        x = k * 6 - round((t * 12) % 6)
        d.rectangle([x, 47, x + 2, 48], fill=TIE)
    draw_train(d, t, 32, 45, TRAIN_SCALE)
    return shifted(img, 5 - 2)


def layer(mood):
    return generate_octopus_image(body_rgb=BODY_RGB, mood=mood, blush_style='dots',
                                  headgear='none', eyewear='none', item_r='none', item_l='none',
                                  size=64, scale=1)


def sparkles(d, fi):
    if fi < 25:
        return
    st = (fi - 25) / 4
    for i, (sx, sy) in enumerate([(26, 22), (38, 20), (32, 17), (24, 27), (40, 26)]):
        a = int(220 * math.sin(((st + i * 0.22) % 1.0) * PI))
        if a > 20:
            d.point([sx, sy], fill=(*GOLD_C[:3], a))
            for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                d.point([sx + dx, sy + dy], fill=(*GOLD_C[:3], a // 3))


TS = 0.6
TRACK_Y = 58


def overlay(fi):
    t = fi / NFRAMES
    img = canvas()
    d = ImageDraw.Draw(img)
    d.line([0, TRACK_Y, 63, TRACK_Y], fill=RAIL, width=1)
    for k in range(-1, 12):
        x = k * 6 - round((t * 12) % 6)
        d.rectangle([x, TRACK_Y + 1, x + 2, TRACK_Y + 2], fill=TIE)
    ox = round(-24 + t * (64 + 48))                       # the body centre travels from off-frame on the left to off-frame on the right
    draw_train(d, t, ox, TRACK_Y, TS)
    sparkles(d, fi)
    return img
