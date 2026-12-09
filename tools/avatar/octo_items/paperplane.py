"""
紙飛機:單體為紙飛機飛行;表情為紙飛機繞著頭頂飛一圈,飛到身後會被 avatar 擋住
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, PI, canvas, sparkles

ID = 'paperplane'
KIND = 'toy'
SINK = False   # 玩具單體直接輸出,不套下沉動畫


def shifted(img, dy):
    out = canvas(); out.paste(img, (0, dy)); return out


PAPER   = (252, 252, 255, 255)
PAPER_S = (205, 214, 232, 255)   # 機身陰影摺面
PAPER_F = (232, 237, 248, 255)   # 尾翼摺面
FOLD    = (150, 166, 200, 255)   # 摺線
TRAIL   = (170, 205, 235, 255)


def alone(fi):
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES
    cx = 36
    cy = 32 + round(math.sin(t * 2 * PI) * 3)            # 上下輕飄
    pitch = math.sin(t * 2 * PI + 0.6) * 0.14            # 機頭微起伏（弧度）
    cs, sn = math.cos(pitch), math.sin(pitch)

    def P(x, y):                                          # 以 (cx,cy) 為中心旋轉
        return (cx + round(x * cs - y * sn), cy + round(x * sn + y * cs))

    # 後方軌跡點（向左流動）
    for k in range(5):
        x = 4 + ((k * 7 - t * 14) % 35)
        y = cy + 3 + round(math.sin((x + t * 20) * 0.35) * 2)
        a = int(60 + 130 * (x - 4) / 35)
        d.point([round(x), y], fill=(*TRAIL[:3], a))
        d.point([round(x) + 1, y], fill=(*TRAIL[:3], a // 2))
    # 風線
    for k, (wy, ph) in enumerate([(-11, 0.0), (11, 0.5)]):
        x = 58 - ((t + ph) % 1.0) * 52
        d.line([round(x), cy + wy, round(x) + 6, cy + wy], fill=(*TRAIL[:3], 150), width=1)

    d.polygon([P(-14, -9), P(-4, 1), P(-13, -2)], fill=PAPER_F)                   # 尾翼摺面
    d.polygon([P(16, 0), P(-14, -9), P(-4, 1)], fill=PAPER)                      # 上翼
    d.polygon([P(16, 0), P(-4, 1), P(-11, 8)], fill=PAPER_S)                     # 下摺機身
    d.line([P(16, 0), P(-4, 1)], fill=FOLD, width=1)                             # 中央摺線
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
    """縮小版紙飛機（機身長約 11px），沿航向旋轉；朝左飛時上下翻面，保持機背朝上"""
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
    """回傳 (back, front):飛機與軌跡在 back(墊在 avatar 後面,飛到身後就被擋住),front 只有星光。"""
    t = fi / NFRAMES
    back = canvas()
    d = ImageDraw.Draw(back)
    for k in range(1, 6):                                 # 軌跡點
        tx, ty, _ = orbit((t - k * 0.018) % 1.0)
        d.point([round(tx), round(ty)], fill=(*TRAIL[:3], 190 - k * 32))
    x, y, h = orbit(t)
    draw_mini_plane(d, x, y, h)
    front = canvas()
    sparkles(ImageDraw.Draw(front), fi)
    return back, front
