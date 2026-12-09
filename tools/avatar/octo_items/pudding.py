"""
布丁:雙頻不規則果凍搖晃;吃的時候焦糖帽先被吃掉、布丁逐口縮小
"""
import math

from PIL import ImageDraw

from octo_item_engine import NFRAMES, PI, canvas, sparkles

ID = 'pudding'
KIND = 'food'
SINK = True   # 食物單體套下沉入電子海動畫


PURIN   = (248, 210,  88, 255)   # 布丁金黃色
PURIN_L = (255, 232, 132, 255)   # 高光
PURIN_D = (210, 165,  52, 255)   # 暗面陰影
CARAMEL = (172,  88,  16, 255)   # 焦糖頂帽


def alone(fi):
    """
    雙頻疊加有機搖晃：
      sway = sin(t * 2π * 1.4) * 0.7 + sin(t * 2π * 3.3) * 0.3
    頂部搖擺 ±2px，底部幾乎固定 ±0-1px → 自然果凍變形感
    """
    img = canvas(); d = ImageDraw.Draw(img)
    t = fi / NFRAMES

    cx, cy = 32, 35
    tw  = 5    # 頂部半寬
    bw  = 9    # 底部半寬
    top_y = cy - 7
    bot_y = cy + 6

    # 雙頻疊加：有機晃動（非規律）
    sway_raw = (math.sin(t * 2 * PI * 1.4) * 0.7
              + math.sin(t * 2 * PI * 3.3) * 0.3)
    top_sway = round(sway_raw * 2)    # 頂部左右搖擺 ±2px
    bot_sway = round(sway_raw * 0.5)  # 底部幾乎不動 ±0-1px

    # 布丁梯形主體
    d.polygon([(cx - tw + top_sway, top_y), (cx + tw + top_sway, top_y),
               (cx + bw + bot_sway, bot_y), (cx - bw + bot_sway, bot_y)], fill=PURIN)

    # 右側暗面陰影
    d.polygon([(cx + top_sway,      top_y), (cx + tw + top_sway, top_y),
               (cx + bw + bot_sway, bot_y), (cx + bot_sway,      bot_y)], fill=PURIN_D)

    # 焦糖頂帽（跟著搖擺）
    d.rectangle([cx - tw + top_sway, top_y,
                 cx + tw + top_sway, top_y + 3], fill=CARAMEL)

    # 左上角高光（subtle）
    d.rectangle([cx - tw + top_sway, top_y,
                 cx - tw + top_sway + 3, top_y + 2], fill=(*PURIN_L[:3], 160))

    return img


_PURIN_STATE = (
    ['full']       * 14 +  # 0-13  完整（含第一口閉眼幀）
    ['two_thirds'] * 5  +  # 14-18 剩 2/3
    ['one_third']  * 5  +  # 19-23 剩 1/3
    ['gone']       * 6     # 24-29 吃完
)


def overlay(fi):
    state = _PURIN_STATE[fi]

    # 生成奧可托基底（每幀使用對應表情）
    layer = canvas()
    d = ImageDraw.Draw(layer)

    # ── 布丁垂直位置 ──────────────────────────────────────────────────────────
    if fi <= 8:
        # ease-out 緩降：pd_cy 從 8（畫面頂部）→ 37（嘴巴稍下方）
        ft   = fi / 8
        ease = 1 - (1 - ft) ** 2
        pd_cy = int(8 + ease * 29)
    else:
        pd_cy = 37

    pd_cx = 32

    # ── 布丁尺寸 ──────────────────────────────────────────────────────────────
    if   state == 'full':
        top_y = pd_cy - 6; bot_y = pd_cy + 6; tw = 5; bw = 8; has_caramel = True
    elif state == 'two_thirds':
        # 第一口後：焦糖帽吃掉 + 頂部 4px 消失，由全梯形 y=27-39 在 1/3 高度插值 tw
        # fraction=(31-27)/(39-27)=1/3, tw_interp=5+1/3*3=6
        top_y = pd_cy - 2; bot_y = pd_cy + 6; tw = 6; bw = 8
        has_caramel = False
    elif state == 'one_third':
        # 第二口後：再吃 4px，fraction=2/3, tw_interp=5+2/3*3=7
        top_y = pd_cy + 2; bot_y = pd_cy + 6; tw = 7; bw = 8
        has_caramel = False
    else:
        tw = bw = 0; has_caramel = False

    # ── 繪製布丁 ──────────────────────────────────────────────────────────────
    if tw > 0 and top_y < bot_y:
        # 抵達後小晃動（frames 9-11）：右 → 左 → 回正
        if   fi == 10: top_sway =  1
        elif fi == 11: top_sway = -1
        else:          top_sway =  0
        bot_sway = 0

        top_y_d = max(0, top_y)   # 確保不超出畫布頂部

        # 梯形主體
        d.polygon([
            (pd_cx - tw + top_sway, top_y_d),
            (pd_cx + tw + top_sway, top_y_d),
            (pd_cx + bw + bot_sway, bot_y),
            (pd_cx - bw + bot_sway, bot_y),
        ], fill=PURIN)

        # 右側暗面陰影
        d.polygon([
            (pd_cx      + top_sway, top_y_d),
            (pd_cx + tw + top_sway, top_y_d),
            (pd_cx + bw + bot_sway, bot_y),
            (pd_cx      + bot_sway, bot_y),
        ], fill=PURIN_D)

        if top_y >= 0:
            if has_caramel:
                # 焦糖頂帽（僅 full 狀態）
                d.rectangle([
                    pd_cx - tw + top_sway, top_y,
                    pd_cx + tw + top_sway, top_y + 3,
                ], fill=CARAMEL)
            else:
                # 焦糖被吃掉後，露出布丁頂面高光
                if bot_y - top_y > 2:
                    d.rectangle([
                        pd_cx - tw + top_sway,     top_y,
                        pd_cx - tw + top_sway + 2, top_y + 1,
                    ], fill=(*PURIN_L[:3], 200))

    # ── 咬下屑屑（每次睜眼後第一幀） ────────────────────────────────────────
    # fi=14: 焦糖屑（咖啡棕）集中在原焦糖帽位置
    # fi=19: 布丁屑（金黃）在新的頂面
    if fi == 14:
        for cx, cy in [(28, 32), (35, 30), (31, 29), (34, 33)]:
            d.point([cx, cy], fill=(*CARAMEL[:3], 175))
    elif fi == 19:
        for cx, cy in [(29, 35), (35, 34), (32, 33)]:
            d.point([cx, cy], fill=(*PURIN_D[:3], 160))

    # ── 金色星光（frames 25-29 滿足段） ──────────────────────────────────────
    sparkles(d, fi)

    return layer
