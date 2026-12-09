"""
積木:單體為散落一地的積木輪流輕彈;表情為 7 塊積木由上掉下疊成城堡
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, PI, canvas, sparkles

ID = 'blocks'
KIND = 'toy'
SINK = False   # 玩具單體直接輸出,不套下沉動畫


RED_B  = ((232,  72,  72, 255), (255, 140, 130, 255), (170,  42,  50, 255))   # 本色 / 亮面 / 暗面
BLUE_B = (( 78, 138, 232, 255), (140, 188, 255, 255), ( 44,  88, 168, 255))
GREEN_B = (( 84, 190, 110, 255), (150, 236, 170, 255), ( 44, 128,  70, 255))
ORANGE_B = ((246, 150,  60, 255), (255, 196, 120, 255), (190,  98,  30, 255))
PURPLE_B = ((156, 108, 214, 255), (200, 164, 250, 255), (102,  64, 158, 255))
YEL_B  = ((250, 200,  64, 255), (255, 232, 130, 255), (196, 144,  30, 255))
MARK   = (255, 255, 255, 230)
DOOR   = (110,  72,  36, 255)   # 城門
SCATTER = [('rect',  9, 9, 30, 36, BLUE_B,   'dots'),
           ('rect', 16, 8,  6, 40, RED_B,    'dot'),
           ('tri',  10, 8, 46, 40, GREEN_B,  None),
           ('rect', 18, 6, 14, 50, YEL_B,    None),
           ('rect',  7, 7, 38, 49, ORANGE_B, None),
           ('rect', 10, 5, 50, 52, PURPLE_B, None)]


def draw_piece(d, x, y, w, h, kind, cols, mark=None):
    """x,y 為左上角；kind: rect 長方形 / tri 三角形（屋頂）"""
    c, lt, dk = cols
    if kind == 'tri':
        for r in range(h):
            wr = max(1, round(w * (r + 1) / h))
            xs = x + (w - wr) // 2
            d.line([xs, y + r, xs + wr - 1, y + r], fill=c, width=1)
            d.point([xs, y + r], fill=lt)
            d.point([xs + wr - 1, y + r], fill=dk)
        d.line([x, y + h - 1, x + w - 1, y + h - 1], fill=dk, width=1)
        return
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=c)
    d.line([x, y, x + w - 1, y], fill=lt, width=1)
    d.line([x, y, x, y + h - 1], fill=lt, width=1)
    d.line([x, y + h - 1, x + w - 1, y + h - 1], fill=dk, width=1)
    d.line([x + w - 1, y, x + w - 1, y + h - 1], fill=dk, width=1)
    if mark == 'door':                                   # 城門
        dw = max(2, w // 3)
        d.rectangle([x + (w - dw) // 2, y + h - max(2, h // 2), x + (w - dw) // 2 + dw - 1, y + h - 2], fill=DOOR)
    elif mark == 'win':                                  # 小窗
        d.point([x + w // 2, y + 2], fill=(255, 238, 150, 255))
    elif mark and w >= 7 and h >= 7:
        cx, cy = x + w // 2, y + h // 2
        if mark == 'dot':
            d.point([cx, cy], fill=MARK)
        elif mark == 'dots':
            d.point([cx - 1, cy - 1], fill=MARK); d.point([cx + 1, cy + 1], fill=MARK)


def alone(fi):
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES
    n = len(SCATTER)
    for k, (kind, w, h, x, y, cols, mark) in enumerate(SCATTER):
        hop = round(2 * max(0.0, math.sin((t - k / n) * 2 * PI)) ** 3)    # 一次只有一塊輕輕彈起
        draw_piece(d, x, y - hop, w, h, kind, cols, mark)
    return img


CASTLE = [('rect', 16, 6, 47, 56, RED_B,    None,   0),     # 底座
          ('rect',  5, 8, 47, 48, BLUE_B,   'win',  3),     # 左塔樓
          ('rect',  5, 8, 58, 48, BLUE_B,   'win',  6),     # 右塔樓
          ('rect',  6, 6, 52, 50, YEL_B,    'door', 9),     # 中間城門
          ('tri',   7, 5, 46, 43, GREEN_B,  None,  12),     # 左尖頂
          ('tri',   7, 5, 57, 43, GREEN_B,  None,  15),     # 右尖頂
          ('tri',   6, 5, 52, 45, ORANGE_B, None,  18)]     # 中間尖頂
FALL = 4                                 # 掉落所需幀數


def overlay(fi):
    img = canvas()
    d = ImageDraw.Draw(img)
    for kind, w, h, x, ry, cols, mark, start in CASTLE:
        if fi < start:
            continue
        p = min((fi - start) / FALL, 1.0)
        y = ry - round(40 * (1 - p) ** 2)
        draw_piece(d, x, y, w, h, kind, cols, mark)       # 落地後不再晃動
    sparkles(d, fi)
    return img
