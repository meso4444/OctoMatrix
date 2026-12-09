"""
octo_generator_feed.py — 餵食奧可托素材生成(與玩耍的生成器互相獨立)

由 octo_generator.generate_all_avatars() 呼叫,產出 avatar/food/ 下的 webm,
隨同 /avatar_renew 的 ZIP 一起經 router 一次性 token 高權解包寫入(不另開寫入路徑)。

每個物件產 4 個檔(檔名與路徑規則由 octo_items 唯一定義):
  {id}.webm                  物件單體(餵食當下 router 直接傳給使用者)
  {id}_eat_{mood}.webm  以該 Agent「實際 avatar」的 happy / excited / love 表情為底,
                              疊上食用內容(SOP 隨機挑一個讓 Agent 發送)

物件清單、檔名規則與畫法都在 octo_items/(每物件一個標準模組),編碼、下沉動畫、疊到 avatar 等共用流程在 octo_item_engine。
"""
from octo_item_engine import build_item_files


def build_feed_files(base_frame_fn, base_frames_per_mood=12, verbose=True, wanted=None):
    """
    base_frame_fn(fi, mood) -> 512x512 RGBA:該 Agent 實際 avatar 的第 fi 幀(mood 為 happy/excited/love)。
    回傳 {相對 avatar/ 的路徑: webm bytes},例如 'food/pudding.webm'、'food/pudding_eat_happy.webm'。
    wanted:只生成這些相對路徑(補齊腳本用),None 代表全部。
    """
    return build_item_files('feed', base_frame_fn, base_frames_per_mood, verbose, wanted)
