"""
彈跳球:海灘球(紅/白/藍/黃扇形)在地面連續彈跳 3 次,落地壓扁、影子隨高度縮放;表情為小球在 avatar 前方邊彈邊左右移動
"""
import math

from PIL import Image, ImageDraw

from octo_item_engine import NFRAMES, canvas, sparkles

ID = 'bounceball'
KIND = 'toy'
SINK = False   # 玩具單體直接輸出,不套下沉動畫


SHADOW = (60, 80, 110)
BEACH = [(232,  64,  64), (255, 255, 255), (70, 130, 232), (250, 204, 70)]   # 海灘球扇形：紅/白/藍/黃
BOUNCES = 3                               # 一個循環彈 3 次


def ball_sprite(r):
    """半徑 r 的海灘球：4 個扇形（繞球心）、中心白點、左上高光、右下暗面；固定不旋轉"""
    n = 2 * r + 1
    spr = Image.new('RGBA', (n, n), (0, 0, 0, 0))
    px = spr.load()
    for y in range(n):
        for x in range(n):
            dx, dy = x - r, y - r
            q = dx * dx + dy * dy
            if q > r * r + 0.3:
                continue
            light = dx + dy < -r * 0.7                      # 左上高光
            dark = dx + dy > r * 0.8                        # 右下暗面
            ang = (math.atan2(dy, dx) + math.pi) / (2 * math.pi)       # 0~1，繞球心分 4 個扇形
            col = BEACH[int(ang * 4) % 4] if q > 1 else (255, 255, 255)
            if light and col != (255, 255, 255):
                col = tuple(min(255, c + 45) for c in col)
            elif dark:
                col = tuple(max(0, c - 45) for c in col)
            px[x, y] = (*col, 255)
    return spr


def bounce_pose(t, height, r):
    """t 為 0-1 的循環進度；回傳 (離地高度, 水平縮放, 垂直縮放)"""
    tau = (t * BOUNCES) % 1.0
    h = height * 4 * tau * (1 - tau)                       # 拋物線
    near = min(tau, 1 - tau)                               # 離落地點的遠近 (0 ~ 0.5)
    if near < 0.08:                                        # 落地瞬間壓扁
        k = 1 - near / 0.08
        return h, 1 + 0.35 * k, 1 - 0.3 * k
    return h, 1.0, 1 + 0.05 * min(1.0, h / height * 2)        # 空中只略拉長一點點，避免變成蛋形


def draw_bounceball(img, cx, ground, r, height, t):
    """在 img 上畫彈跳球：球心 x 為 cx，地面 y 為 ground，球半徑 r，最大彈跳高度 height"""
    h, sx, sy = bounce_pose(t, height, r)
    d = ImageDraw.Draw(img)
    sw = round(r * (1.3 - 0.5 * min(1.0, h / height)))     # 球越高影子越小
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
    cx = round(32 + 22 * math.sin(2 * math.pi * t))         # 左右來回移動（一個循環一趟，首尾相接）
    draw_bounceball(img, cx, 61, 4, 14, t)           # 球半徑 4、最高彈到球心約 y=43（不遮住眼睛）
    sparkles(ImageDraw.Draw(img), fi)
    return img
