# 餵食 / 玩耍 腳本觸發鏈路

餵食(feed)與玩耍(play)是兩個互相獨立的功能,各自有模組、參數、提示詞、router 處理與素材生成器。下圖左右兩側結構對稱,只列 feed 的檔名時,play 把 feed 換成 play 即可。

## 1. 檔案角色總覽 (依時間先後:何時生成、何時使用)

avatar 素材只在「階段 A」生成(階段 A1 表情先出、階段 A2 餵食/玩耍在背景分批補齊);階段 B 點餵食/玩耍只取現成檔,不生成。三個階段各一張圖,彼此獨立。

### 階段 0 安裝期 (只做一次)

```mermaid
flowchart LR
    C1["setup_agent_env.py<br/>複製生成器、引擎與物件模組"] --> C2["config_wizard.py<br/>建餵食與玩耍按鈕"]
```

### 階段 A 生成素材 (新建或點重塑形象時,表情先出、餵食/玩耍背景分批補齊)

```mermaid
flowchart TD
    A1["觸發: 新建奧可托 或 /avatar_renew"]
    A2["奧可托執行 octo_generator.py"]
    A3["階段一: 前景產出 13 個 webm 表情 base + 12<br/>約 5 秒, 以 Token 上傳, router 解包並發續傳憑證"]
    A4["生成器啟動背景子程序後立即結束, 奧可托繼續回覆用戶"]
    A5["階段二: 背景逐物件一批 共 16 批 餵食 8 + 玩耍 8<br/>nice 19, 綁同一顆 CPU, 憑證上傳 food/ toy/"]
    A6["各包全部物件齊備: router 直發系統文案通知用戶"]
    A1 --> A2
    A2 --> A3
    A3 --> A4
    A4 --> A5
    A5 --> A6
```

### 階段 B 執行期 (每次點餵食或玩耍,只取現成檔,不生成)

```mermaid
flowchart TD
    B1["使用者點餵食或玩耍,輸入編號"]
    B2["telegram_gateway.py 轉給 octo_router.py"]
    B3["feed.py / play.py 計次與冷卻"]
    B4["傳 avatar/ 內現成 sticker"]
    B5["config.py 提示詞注入奧可托"]
    B1 --> B2
    B2 --> B3
    B3 --> B4
    B4 --> B5
```

## 2. 使用者點按鈕到奧可托回覆 (執行期主鏈路)

```mermaid
sequenceDiagram
    participant U as 使用者 (Telegram)
    participant G as telegram_gateway.py
    participant R as octo_router.py
    participant M as feed.py / play.py
    participant C as config.py
    participant A as 奧可托 (tmux 內 agent)

    U->>G: 點 🍮 餵食 (或 🎈 玩耍)
    G->>R: 轉發按鈕文字
    R->>U: USER_STATES 暫存指令, 回覆 prompt (請輸入編號 + menu_text)
    U->>G: 輸入編號
    G->>R: 轉發編號
    R->>R: 組出 /feed 編號 → _handle_feed
    alt 阻斷中 (GHOST 輪替 / 修復)
        R->>U: 同一般訊息的阻斷回覆 (喚醒深海回音, 附 sticker), 不計次, 不注入
    else 未阻斷
        R->>M: get_item(編號)
        alt 編號不合法
            R->>U: 請輸入物件編號: menu_text
        else 素材不存在 (avatar/food 無檔)
            R->>U: 請先 /avatar_renew
        else tmux 視窗不存在
            R->>U: 視窗目前不存在, 請稍後再試 (不計次)
        else 合法
            R->>M: try_count (flock, avatar_state/*_count.txt)
            M-->>R: status (ok / cooldown / full) + 次數
            alt ok (通過, 已計次 +1)
                R->>U: 傳物件 sticker (avatar/food/{id}.webm)
                R->>M: pick_overlay_rel (隨機 happy/excited/love)
                R->>C: get_feed_prompt(ok, 次數, 物件, overlay)
                R->>A: injector.inject(SOP prompt)
                A->>U: 傳疊加 emoji sticker + 一句開心回應
            else cooldown (冷卻中, 不計次, 不傳物件 sticker)
                R->>C: get_feed_prompt(cooldown, 次數)
                R->>A: injector.inject(SOP prompt)
                A->>U: 溫柔請使用者晚點再來
            else full (今日已滿, 不計次, 不傳物件 sticker)
                R->>C: get_feed_prompt(full, 次數)
                R->>A: injector.inject(SOP prompt)
                A->>U: 溫柔請使用者明天再來
            end
        end
    end
```

## 3. 計次判斷 (feed.py / play.py 的 try_count)

```mermaid
flowchart TD
    S["try_count 開始"] --> L["flock avatar_state/.feed.lock"]
    L --> R["讀 feed_count.txt"]
    R --> D{"檔案 mtime 是今天?"}
    D -- 否/缺檔/壞檔 --> Z["視為 0 次"]
    D -- 是 --> N["n = 檔內數字"]
    Z --> F
    N --> F{"n 達到 daily_limit?"}
    F -- 是 --> FULL["回 full, 不寫檔"]
    F -- 否 --> CD{"n 在 cooldown_counts<br/>且距上次不足 cooldown_sec?"}
    CD -- 是 --> COOL["回 cooldown, 不寫檔"]
    CD -- 否 --> W["寫 tmp, os.replace, utime<br/>回 ok, n+1"]
```

## 4. 素材生成鏈路 (/avatar_renew)

```mermaid
sequenceDiagram
    autonumber
    actor U as 使用者
    participant R as router
    participant A as 奧可托(Agent)
    participant G as octo_generator.py 前景
    participant B as octo_generator.py --stage2 背景

    U->>R: /avatar_renew
    R->>R: 產生 15 分鐘一次性 token
    R->>A: inject AVATAR_RENEW_PROMPT
    A->>G: 執行 toolbox/octo_generator.py --token
    Note over G: 綁同一顆 CPU, 階段一: base + 12 表情(約 5 秒)
    G->>R: POST /api/internal/avatar/update + token
    R->>R: 驗 token(燒毀)/備份舊頭像(僅此一次)/清舊 food toy/解包
    R-->>G: 成功 + stage_ticket
    G->>B: 啟動背景子程序(新工作階段, 輸出導向日誌)
    G-->>A: 表情更新成功, 素材背景生成中, Exit 0
    A-->>U: 回覆形象更新結果
    loop 16 批, 每批一個物件(單體 + 3 表情疊加)
        Note over B: nice 19, 綁同一顆 CPU, 底圖為實際 avatar 重畫
        B->>R: POST /api/internal/avatar/stage + ticket
        R->>R: 驗 ticket/路徑/大小/批數, 原子落檔(單體最後寫), 效期延 10 分鐘
        opt 某包全部物件單體都齊備且本輪未通知
            R-->>U: 系統文案: 餵食(或玩耍)素材已準備好
        end
    end
    B->>R: 最後一批 final=1
    R->>R: 銷毀 ticket
```

- 生成期間按尚未齊備的物件,router 回「素材還在深海裡慢慢生成」(有有效 ticket);沒有 ticket 且缺檔才回「請先執行 /avatar_renew」。
- 生成器程序(任何 Agent、階段一與二)啟動即綁定同一顆 CPU,多個 Agent 同時建立 avatar 時總用量結構上不超過 1 core;階段二另加 nice 19。
- 舊版生成器(zip 內仍含 food/ toy/)router 照舊整包解包、不發 ticket。

## 5. 安裝與選單建立

```mermaid
flowchart TD
    START["start_octo_services.sh"] --> SE["setup_agent_env.py --all"]
    SE --> D1["建 avatar/food, avatar/toy, avatar_state<br/>chmod 755"]
    SE --> D3["複製 octo_generator_feed.py _play.py 到 toolbox<br/>(不複製 feed.py / play.py:那是 router 專用)"]
    SE --> D4["複製 octo_item_engine.py 與 octo_items/ 到 toolbox"]
    PV["config_wizard.py(選單管理)"] --> BTN["build_menu: 🍮 餵食, 🎈 玩耍<br/>prompt 含 feed.menu_text / play.menu_text"]
    BTN --> YAML["config.yaml menu"]
    YAML --> CM["config.CUSTOM_MENU"]
    CM --> MENU["/menu 與按鈕鍵盤"]
    CM --> ROUTE["router 比對按鈕文字 → /feed {input}"]
```

## 6. 參數來源

| 參數 | 來源 | 預設 | 使用者 |
|---|---|---|---|
| FEED_DAILY_LIMIT / FEED_COOLDOWN_SEC / FEED_COOLDOWN_COUNTS | config.yaml `feed:` | 9 / 3600 / [3,6] | _handle_feed → feed.try_count, get_feed_prompt |
| PLAY_DAILY_LIMIT / PLAY_COOLDOWN_SEC / PLAY_COOLDOWN_COUNTS | config.yaml `play:` | 9 / 3600 / [3,6] | _handle_play → play.try_count, get_play_prompt |


## 7. 素材盤點 (generate_all_avatars 一次產出,共 77 個 webm)

| 類別 | 路徑 | 數量 | 清單 |
|---|---|---|---|
| 基本表情 | avatar/base.webm、avatar/emojis/ | 13 | base, happy, love, wink, surprised, thinking, angry, sad, excited, cool, sleepy, sleeping, embarrassed |
| 餵食 | avatar/food/ | 32 | pudding(布丁)、dango(糰子)、drink(珍奶)、shrimp(炸蝦)、watermelon(西瓜)、fries(薯條)、strawberry(草莓)、apple(蘋果) 各 4 個:{id}.webm、{id}_eat_happy、{id}_eat_excited、{id}_eat_love |
| 玩耍 | avatar/toy/ | 32 | bubbles(泡泡)、sailboat(帆船)、pinwheel(風車)、paperplane(紙飛機)、train(小火車)、blocks(積木)、bounceball(彈跳球)、xylophone(木琴) 各 4 個:{id}.webm、{id}_play_happy、{id}_play_excited、{id}_play_love |

13 + 32 + 32 = 77。餵食與玩耍合計 64 個。

## 8. 新增物件與既有用戶補齊
- 新增物件:在 tools/avatar/octo_items/ 新增一個標準模組(介面見 octo_items/__init__.py)並把 ID 加進 octo_items/__init__.py 的 IDS(物件清單與檔名規則的唯一來源),在 feed.py / play.py 的 ITEMS 登記編號與名稱(載入時會檢查 ITEMS 的 ID 與 IDS 一致,不一致就報錯);按鈕與選單由 ITEMS 自動帶出。原始示範腳本不進 core,存放於 OctoFriends 的 avatar_designing/item_reference/。
- 會繞到 avatar 後方的物件(例如紙飛機)讓 overlay(fi) 回傳 (back, front),疊加時 back 墊在 avatar 後面、front 蓋在前面。
- 既有用戶不必 /avatar_renew:升級後執行 tools/avatar/octo_avatar_backfill.py(--agent NAME 或 --all,可加 --dry-run),只補缺的 food / toy webm、不覆蓋既有檔(加 --overwrite 則全部重新生成並覆蓋,舊檔留成 .bak);底圖解碼用戶現有的 emojis/happy、excited、love.webm,不需 avatar 參數。
- 互動 prompt 為輕量版(不套完整 SOP):發一張貼圖 + 用 matrix_notifier 發一則文字,回應 200 字內,。

## 9. 物件程式檔結構(tools/avatar/)
```
feed.py / play.py            router 專用:編號與顯示名稱 ITEMS、計次/冷卻、挑 overlay;檔名規則與 ID 引用 octo_items(不複製給 Agent)
tools/avatar/
├─ octo_item_engine.py       共用引擎:放大、VP9 編碼、下沉動畫、表情時間軸、咬屑、星光、三口吃法、疊到 avatar、建檔流程
├─ octo_generator_feed.py    薄封裝:build_feed_files → 引擎 build_item_files
├─ octo_generator_play.py    薄封裝:build_play_files → 引擎 build_item_files
├─ octo_avatar_backfill.py   補齊既有用戶缺檔(--dry-run / --overwrite)
└─ octo_items/               __init__.py:IDS、LAYOUT、MOODS、檔名規則(物件清單與檔名規則唯一來源,純資料)
                             每物件一個標準模組(alone / overlay / ID / KIND / SINK)
   ├─ 餵食:pudding dango drink shrimp watermelon fries strawberry apple
   └─ 玩耍:bubbles sailboat pinwheel paperplane train blocks bounceball xylophone
```
物件模組只放畫法與參數;改編碼、動畫工具或疊加方式只改 octo_item_engine.py 一處。
