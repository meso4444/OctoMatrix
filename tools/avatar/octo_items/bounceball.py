"""
Bouncy ball: a beach ball (red/white/blue/yellow sectors) bounces 3 times in a row on the ground, squashing on landing, with its shadow scaling with height; for the expressions the ball bounces in front of the avatar while moving left and right
"""
import math

from PIL import Image, ImageDraw

from octo_item_engine import NFRAMES, canvas, sparkles

ID = 'bounceball'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


SHADOW = (60, 80, 110)
BEACH = [(232,  64,  64), (255, 255, 255), (70, 130, 232), (250, 204, 70)]   # beach-ball sectors: red/white/blue/yellow
BOUNCES = 3                               # bounces 3 times per cycle


def ball_sprite(r):
    """A beach ball of radius r: 4 sectors (around the centre), a white dot in the centre, a highlight at the upper left, a dark side at the lower right; fixed, no rotation"""
    n = 2 * r + 1
    spr = Image.new('RGBA', (n, n), (0, 0, 0, 0))
    px = spr.load()
    for y in range(n):
        for x in range(n):
            dx, dy = x - r, y - r
            q = dx * dx + dy * dy
            if q > r * r + 0.3:
                continue
            light = dx + dy < -r * 0.7                      # highlight at the upper left
            dark = dx + dy > r * 0.8                        # dark side at the lower right
            ang = (math.atan2(dy, dx) + math.pi) / (2 * math.pi)       # 0~1, divided into 4 sectors around the centre
            col = BEACH[int(ang * 4) % 4] if q > 1 else (255, 255, 255)
            if light and col != (255, 255, 255):
                col = tuple(min(255, c + 45) for c in col)
            elif dark:
                col = tuple(max(0, c - 45) for c in col)
            px[x, y] = (*col, 255)
    return spr


def bounce_pose(t, height, r):
    """t is the cycle progress from 0-1; returns (height above the ground, horizontal scale, vertical scale)"""
    tau = (t * BOUNCES) % 1.0
    h = height * 4 * tau * (1 - tau)                       # parabola
    near = min(tau, 1 - tau)                               # distance from the landing point (0 ~ 0.5)
    if near < 0.08:                                        # squashed at the moment of landing
        k = 1 - near / 0.08
        return h, 1 + 0.35 * k, 1 - 0.3 * k
    return h, 1.0, 1 + 0.05 * min(1.0, h / height * 2)        # only slightly stretched in the air, to avoid turning egg-shaped


def draw_bounceball(img, cx, ground, r, height, t):
    """Draw the bouncing ball on img: the ball's centre x is cx, the ground y is ground, the ball radius is r, the maximum bounce height is height"""
    h, sx, sy = bounce_pose(t, height, r)
    d = ImageDraw.Draw(img)
    sw = round(r * (1.3 - 0.5 * min(1.0, h / height)))     # the higher the ball, the smaller the shadow
    d.ellipse([cx - sw, ground - 1, cx + sw, ground + 1], fill=(*SHADOW, 90))
    spr = ball_sprite(r)
    w, hh = max(3, round(spr.width * sx)), max(3, round(spr.height * sy))
    spr = spr.resize((w, hh), Image.NEAREST)
    img.alpha_composite(spr, (cx - w // 2, round(ground - h - hh)))


def alone(fi):
    img = canvas()
    draw_bounceball(img, 32, 52, 7, 24, fi / NFRAMES)
    return img


def overlay(fi):
    img = canvas()
    t = fi / NFRAMES
    cx = round(32 + 22 * math.sin(2 * math.pi * t))         # moves back and forth left and right (one trip per cycle, the ends join up)
    draw_bounceball(img, cx, 61, 4, 14, t)           # ball radius 4, bounces up to a ball centre of about y=43 at most (does not cover the eyes)
    sparkles(ImageDraw.Draw(img), fi)
    return img
