"""
木琴:六根彩虹音條架在木框上,小槌由左到右依序敲過,被敲到的音條下沉亮起並飄出音符;表情為 avatar 腳邊的小木琴
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, canvas, sparkles

ID = 'xylophone'
KIND = 'toy'
SINK = False   # 玩具單體直接輸出,不套下沉動畫


BARS = [((232,  72,  72, 255), (255, 140, 130, 255), (170,  42,  50, 255)),    # 紅
        ((246, 150,  60, 255), (255, 196, 120, 255), (190,  98,  30, 255)),    # 橘
        ((250, 200,  64, 255), (255, 232, 130, 255), (196, 144,  30, 255)),    # 黃
        (( 84, 190, 110, 255), (150, 236, 170, 255), ( 44, 128,  70, 255)),    # 綠
        (( 78, 138, 232, 255), (140, 188, 255, 255), ( 44,  88, 168, 255)),    # 藍
        ((156, 108, 214, 255), (200, 164, 250, 255), (102,  64, 158, 255))]    # 紫
FRAME_C = (150, 108,  64, 255)
FRAME_D = (110,  76,  40, 255)
STICK   = (196, 156, 100, 255)
HEAD    = (236, 236, 244, 255)
NOTE_C  = ( 60,  70, 110)
N = len(BARS)


def draw_note(d, x, y, a, color=NOTE_C):
    """小音符 ♪：3×2 的符頭 + 直桿 + 小旗，左上角 (x, y)"""
    c = (*color, a)
    d.rectangle([x, y + 4, x + 2, y + 5], fill=c)
    d.line([x + 2, y, x + 2, y + 4], fill=c, width=1)
    d.point([x + 3, y], fill=c)
    d.point([x + 3, y + 1], fill=c)


def draw_xylophone(d, t, x0, yc, bw, gap, hs, rail_t, lift, stick, head_r, note_rise, note_a=255):
    """木琴 + 小槌 + 音符。x0 為最左音條左緣、yc 為音條垂直中心；
    bw/gap 音條寬/間距、hs 各音條高度、rail_t 木框粗細、lift 小槌抬起高度、
    stick 槌柄長度、head_r 槌頭半徑、note_rise 音符上升距離"""
    cxs = [x0 + k * (bw + gap) + bw // 2 for k in range(N)]
    tops = [yc - hs[k] // 2 for k in range(N)]
    pos = t * N
    cur, u = int(pos) % N, pos % 1.0                    # 目前敲第幾根、該根內的進度

    # 木框（兩條橫木），先畫在音條下面
    x_end = x0 + N * bw + (N - 1) * gap
    for ry in (yc - hs[0] // 2 + max(2, hs[0] // 6), yc + hs[0] // 2 - max(2, hs[0] // 6) - rail_t + 1):
        d.rectangle([x0 - 2, ry, x_end + 1, ry + rail_t - 1], fill=FRAME_C)
        d.line([x0 - 2, ry + rail_t - 1, x_end + 1, ry + rail_t - 1], fill=FRAME_D, width=1)

    # 音條（被敲中時下沉 1px 並變亮）
    for k in range(N):
        c, lt, dk = BARS[k]
        hit = (k == cur and 0.4 <= u < 0.8)
        y0 = tops[k] + (1 if hit else 0)
        d.rectangle([cxs[k] - bw // 2, y0, cxs[k] - bw // 2 + bw - 1, y0 + hs[k] - 1], fill=lt if hit else c)
        d.line([cxs[k] - bw // 2, y0, cxs[k] - bw // 2 + bw - 1, y0], fill=lt, width=1)
        d.line([cxs[k] - bw // 2, y0 + hs[k] - 1, cxs[k] - bw // 2 + bw - 1, y0 + hs[k] - 1], fill=dk, width=1)

    # 音符：每根被敲中（u=0.4）時從該根上方生出，往上飄、漸漸淡出
    for k in range(N):
        age = (t - (k + 0.4) / N) % 1.0
        if age < 0.4:
            a = int(note_a * (1 - age / 0.4))
            sway = round(math.sin(age * 14) * 1.5)
            draw_note(d, cxs[k] - 1 + sway, tops[k] - 7 - round(note_rise * age / 0.4), a)

    # 小槌：u=0→0.4 落下、0.4→0.8 抬起、0.8→1 平移到下一根上方
    if u < 0.4:
        off = 1 - u / 0.4
    elif u < 0.8:
        off = (u - 0.4) / 0.4
    else:
        off = 1.0
    nxt = (cur + 1) % N
    hx = cxs[cur] + (cxs[nxt] - cxs[cur]) * (max(0.0, u - 0.8) / 0.2)
    hy = tops[cur] - head_r - round(lift * off)
    d.line([hx, hy, hx + stick, hy - stick], fill=STICK, width=1)
    d.line([hx + 1, hy, hx + stick + 1, hy - stick], fill=STICK, width=1)
    d.ellipse([hx - head_r, hy - head_r, hx + head_r, hy + head_r], fill=HEAD)


def alone(fi):
    img = canvas(); d = ImageDraw.Draw(img)
    draw_xylophone(d, fi / NFRAMES, x0=12, yc=40, bw=5, gap=2, hs=[24, 21, 19, 16, 14, 12],
                   rail_t=2, lift=7, stick=9, head_r=2, note_rise=14)
    return img


def overlay(fi):
    img = canvas()
    d = ImageDraw.Draw(img)
    draw_xylophone(d, fi / NFRAMES, x0=14, yc=58, bw=5, gap=1, hs=[10, 9, 8, 7, 6, 6],
                   rail_t=1, lift=5, stick=6, head_r=1, note_rise=16, note_a=230)
    sparkles(d, fi)
    return img
