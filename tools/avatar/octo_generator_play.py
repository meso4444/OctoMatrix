"""
octo_generator_play.py — 玩耍奧可托素材生成(與餵食的生成器互相獨立)

由 octo_generator.generate_all_avatars() 呼叫,產出 avatar/toy/ 下的 webm,
隨同 /avatar_renew 的 ZIP 一起經 router 一次性 token 高權解包寫入(不另開寫入路徑)。

每個物件產 4 個檔(檔名與路徑規則由 octo_items 唯一定義):
  {id}.webm                  物件單體(玩耍當下 router 直接傳給使用者)
  {id}_play_{mood}.webm  以該 Agent「實際 avatar」的 happy / excited / love 表情為底,
                              疊上玩樂內容(SOP 隨機挑一個讓 Agent 發送)

物件清單、檔名規則與畫法都在 octo_items/(每物件一個標準模組),編碼、疊到 avatar 等共用流程在 octo_item_engine。
"""
from octo_item_engine import build_item_files


def build_play_files(base_frame_fn, base_frames_per_mood=12, verbose=True, wanted=None):
    """
    base_frame_fn(fi, mood) -> 512x512 RGBA:該 Agent 實際 avatar 的第 fi 幀(mood 為 happy/excited/love)。
    回傳 {相對 avatar/ 的路徑: webm bytes},例如 'toy/bubbles.webm'、'toy/bubbles_play_happy.webm'。
    wanted:只生成這些相對路徑(補齊腳本用),None 代表全部。
    """
    return build_item_files('play', base_frame_fn, base_frames_per_mood, verbose, wanted)
