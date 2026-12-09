"""
Xylophone: six rainbow bars mounted on a wooden frame, a small mallet strikes them in turn from left to right, the struck bar sinks, lights up and releases a musical note; for the expressions it is a small xylophone at the avatar's feet
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, canvas, sparkles

ID = 'xylophone'
KIND = 'toy'
SINK = False   # standalone toy is output directly, no sinking animation


BARS = [((232,  72,  72, 255), (255, 140, 130, 255), (170,  42,  50, 255)),    # red
        ((246, 150,  60, 255), (255, 196, 120, 255), (190,  98,  30, 255)),    # orange
        ((250, 200,  64, 255), (255, 232, 130, 255), (196, 144,  30, 255)),    # yellow
        (( 84, 190, 110, 255), (150, 236, 170, 255), ( 44, 128,  70, 255)),    # green
        (( 78, 138, 232, 255), (140, 188, 255, 255), ( 44,  88, 168, 255)),    # blue
        ((156, 108, 214, 255), (200, 164, 250, 255), (102,  64, 158, 255))]    # purple
FRAME_C = (150, 108,  64, 255)
FRAME_D = (110,  76,  40, 255)
STICK   = (196, 156, 100, 255)
HEAD    = (236, 236, 244, 255)
NOTE_C  = ( 60,  70, 110)
N = len(BARS)


def draw_note(d, x, y, a, color=NOTE_C):
    """Small musical note ♪: a 3×2 note head + a straight stem + a small flag, upper-left corner (x, y)"""
    c = (*color, a)
    d.rectangle([x, y + 4, x + 2, y + 5], fill=c)
    d.line([x + 2, y, x + 2, y + 4], fill=c, width=1)
    d.point([x + 3, y], fill=c)
    d.point([x + 3, y + 1], fill=c)


def draw_xylophone(d, t, x0, yc, bw, gap, hs, rail_t, lift, stick, head_r, note_rise, note_a=255):
    """Xylophone + mallet + notes. x0 is the left edge of the leftmost bar, yc is the vertical centre of the bars;
    bw/gap bar width/spacing, hs the height of each bar, rail_t the thickness of the wooden frame, lift the height the mallet is raised,
    stick the length of the mallet handle, head_r the radius of the mallet head, note_rise the distance a note rises"""
    cxs = [x0 + k * (bw + gap) + bw // 2 for k in range(N)]
    tops = [yc - hs[k] // 2 for k in range(N)]
    pos = t * N
    cur, u = int(pos) % N, pos % 1.0                    # which bar is being struck now, and the progress within that bar

    # wooden frame (two crossbars), drawn first beneath the bars
    x_end = x0 + N * bw + (N - 1) * gap
    for ry in (yc - hs[0] // 2 + max(2, hs[0] // 6), yc + hs[0] // 2 - max(2, hs[0] // 6) - rail_t + 1):
        d.rectangle([x0 - 2, ry, x_end + 1, ry + rail_t - 1], fill=FRAME_C)
        d.line([x0 - 2, ry + rail_t - 1, x_end + 1, ry + rail_t - 1], fill=FRAME_D, width=1)

    # bars (a struck bar sinks 1px and brightens)
    for k in range(N):
        c, lt, dk = BARS[k]
        hit = (k == cur and 0.4 <= u < 0.8)
        y0 = tops[k] + (1 if hit else 0)
        d.rectangle([cxs[k] - bw // 2, y0, cxs[k] - bw // 2 + bw - 1, y0 + hs[k] - 1], fill=lt if hit else c)
        d.line([cxs[k] - bw // 2, y0, cxs[k] - bw // 2 + bw - 1, y0], fill=lt, width=1)
        d.line([cxs[k] - bw // 2, y0 + hs[k] - 1, cxs[k] - bw // 2 + bw - 1, y0 + hs[k] - 1], fill=dk, width=1)

    # notes: when each bar is struck (u=0.4) a note is born above it, floats up and gradually fades out
    for k in range(N):
        age = (t - (k + 0.4) / N) % 1.0
        if age < 0.4:
            a = int(note_a * (1 - age / 0.4))
            sway = round(math.sin(age * 14) * 1.5)
            draw_note(d, cxs[k] - 1 + sway, tops[k] - 7 - round(note_rise * age / 0.4), a)

    # mallet: u=0->0.4 falls, 0.4->0.8 lifts, 0.8->1 shifts to above the next bar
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
