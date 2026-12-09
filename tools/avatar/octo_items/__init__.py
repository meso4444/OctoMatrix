"""
octo_items — 餵食/玩耍物件標準模組

每個物件一個模組,介面一致:
  ID        物件 ID(與 feed.py / play.py 的 ITEMS 對應)
  KIND      'food' 或 'toy'
  SINK      True:單體套下沉入電子海動畫(食物);False:單體直接輸出(玩具)
  alone(fi)    回傳 64x64 RGBA 物件單體第 fi 幀(0-29)
  overlay(fi)  回傳 64x64 RGBA 吃/玩動畫的物件層(不含章魚),
               或 (back, front):物件會繞到 avatar 後方時,back 墊後、front 蓋前
物件模組只放畫法與參數;編碼、放大、下沉、咬屑、星光、疊到 avatar 都在 octo_item_engine。

本檔同時是「有哪些物件」與「檔名規則」的唯一來源(純資料,不 import PIL):
  IDS      餵食(feed)與玩耍(play)各自的物件 ID 有序清單
  LAYOUT   各類的素材目錄與動作名稱
  MOODS    疊加表情
  item_rel / overlay_rel  物件單體與疊加表情檔的相對路徑(相對 avatar/)
生成器、引擎、backfill 讀這裡;router 側的 feed.py / play.py 也引用這裡的檔名規則,
並在載入時檢查自己的 ITEMS 與 IDS 一致。物件編號與中文顯示名稱只在 feed.py / play.py。
"""
import importlib

MOODS = ('happy', 'excited', 'love')

IDS = {
    'feed': ('pudding', 'dango', 'drink', 'shrimp', 'watermelon', 'fries', 'strawberry', 'apple'),
    'play': ('bubbles', 'sailboat', 'pinwheel', 'paperplane', 'train', 'blocks', 'bounceball', 'xylophone'),
}

LAYOUT = {
    'feed': {'dir': 'food', 'action': 'eat'},
    'play': {'dir': 'toy', 'action': 'play'},
}


def item_rel(kind, item_id):
    """物件單體檔的相對路徑(相對 avatar/),例如 food/pudding.webm。"""
    return f"{LAYOUT[kind]['dir']}/{item_id}.webm"


def overlay_rel(kind, item_id, mood):
    """疊加表情檔的相對路徑(相對 avatar/),例如 food/pudding_eat_happy.webm。"""
    return f"{LAYOUT[kind]['dir']}/{item_id}_{LAYOUT[kind]['action']}_{mood}.webm"


def get(item_id):
    """依物件 ID 取得標準模組;ID 不在 IDS 內拋 KeyError。"""
    if not any(item_id in ids for ids in IDS.values()):
        raise KeyError(item_id)
    return importlib.import_module(f'octo_items.{item_id}')
