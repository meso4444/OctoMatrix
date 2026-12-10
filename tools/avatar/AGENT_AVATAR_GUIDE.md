
# Matrix Agent Avatar 視覺形象建構指南

本指南引導 Agents 基於 **自主意志與個人喜好**，建構代表其靈魂的視覺形象。

---

## 🚀 一、 形象建構與生成 SOP

### 1. 喜好決策與思考框架
Agent 應依據個人喜好進行設計，不應受到拘束。建議思考維度：
- **配色偏好 (Color)**：選取一組 RGB。反映你的性格與底色。
- **符號隱喻 (Accessories)**：選取具備個人認同感的頭飾與眼鏡。
- **職能與愛好 (Items)**：選取 1-2 件體現你職能或個人興趣的持物。
- **靈魂特徵 (Blush)**：選取符合氣質的腮紅樣式。**（腮紅為靈魂組件，為強制必備項）**

### 2. 一鍵生成基礎形象與表情包
- 不需要手動指定 `--name` 或逐個對應 `--mood` 生成。
- 直接使用一鍵生成命令，腳本會自動在記憶體中一次性產出 `base.webm` 與所有固定的 12 款表情包 WebM，並自動封裝為 ZIP 發送給 Router API 進行高權覆寫更新。
```bash
# 一鍵生成指令範例：
python3 toolbox/octo_generator.py --color 41 128 185 --headgear grad --eyewear monocle --item_r magnifier --blush_style oval --token <YourToken>
```

### 3. 最終成果展示與說明 (Final Showcase)
完成生成後，**必須向使用者發送訊息展示成果**，內容需包含：
1.  執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{mood}.webm 發符合當下心情的貼圖。
2.  **動機自述**：詳細說明為何選取該配色、配件與持物，向使用者介紹你的視覺靈魂，同時把此內容筆記在avatar/avatar.md。

---

## 🛠️ 二、 生成參數詳解 (Parameter Reference)

| 參數 | 類型 | 說明與預設值 | 範例 |
| :--- | :--- | :--- | :--- |
| `--color` | Int x3 | 本體顏色 (R G B)，預設 `150 150 150`。 | `41 128 185` |
| `--headgear` | String | 頭部配件 ID。預設 `none`。 | `grad`, `crown` |
| `--eyewear` | String | 眼部配件 ID。預設 `none`。 | `round_glasses` |
| `--item_r` | String | 右手持物 ID。預設 `none`。 | `magnifier` |
| `--item_l` | String | 左手持物 ID。預設 `none`。 | `letter` |
| `--blush_style`| String | 腮紅幾何樣式。預設 `oval`。 | `hearts`, `lightning` |
| `--shape` | String | 本體形狀系列，`default`/`cat`/`devil`。預設 `default`。選 `cat`/`devil` 時 `--headgear` 改指向對應樣式 key。 | `cat`, `devil` |

---

## 👒 三、 資產與情緒索引 (Asset Index)

> `HEADGEAR_OPTS` / `ITEM_OPTS` 現在是由 `_scan_option_ids()` 動態從程式碼原始碼掃描產生，不再是手動維護的寫死清單，因此執行 `--help` 看到的選項一定跟下方清單、跟實際程式邏輯完全同步。

### 1. 持物 ID (81 款，`--item_r` / `--item_l` 共用)
`alarm_clock`, `alarm_clock_red`, `alarm_clock_yellow`, `axe`, `baguette`, `balloon`, `battery`, `bell`, `book`, `book_blue`, `book_magic`, `book_pink`, `bouquet_green`, `bouquet_kraft`, `bouquet_lavender`, `bow`, `brush_a`, `burger`, `cake`, `camera_a`, `camera_b`, `camera_c`, `candle_lantern`, `candy`, `candy_blue`, `candy_cane`, `candy_orange`, `candy_pink`, `candy_purple`, `candy_yellow`, `chinese_lantern`, `coffee_cup`, `compass`, `crystal_ball`, `donut_a`, `donut_b`, `donut_c`, `drumstick`, `duck`, `dumbbell`, `fan_a`, `fan_b`, `fan_c`, `flower`, `gameboy`, `gift_box_blue`, `gift_box_purple`, `gift_box_red`, `gingerbread`, `guitar`, `handbag_a`, `handbag_b`, `handbag_c`, `ice_cream`, `journal`, `key`, `laptop`, `letter`, `lollipop`, `magnifier`, `medal`, `medal_star`, `microphone`, `onigiri`, `plant_cactus`, `plant_leaf`, `potion_green`, `potion_purple`, `potion_red`, `shield`, `smartphone`, `spear`, `switch`, `sword`, `telescope`, `textbook`, `tree_star`, `umbrella`, `wand`, `wreath`, `xmas_stocking`

另外 `--item_r` / `--item_l` 皆可設為 `none`（不持道具，預設值），未計入以上 81 款計數。`chinese_lantern`(紅色中式燈籠)跟`candle_lantern`(西式蠟燭提燈，sumikko提供)是兩款視覺風格不同的獨立道具，選用時請注意風格區分。

### 2. 頭部配件 ID (50 款，`--shape cat/devil` 時 `--headgear` 改指向下方第 5 節的貓咪/惡魔系列樣式)
`antenna`, `apple`, `bear_ears`, `beret`, `bucket_hat`, `bunny_ears`, `cap`, `cap_black`, `cap_red`, `chef`, `cherry`, `cowboy_hat`, `cowboy_hat_brown`, `crown`, `fish`, `flower_crown`, `frog`, `grad`, `halo`, `hard_hat`, `headphones`, `ice_crown`, `jester`, `kabuto`, `kabuto_black`, `kabuto_red`, `magic_hat`, `mushroom`, `ninja`, `nurse`, `paper_boat`, `pirate`, `police`, `pompom_beanie`, `pompom_beanie_green`, `pompom_beanie_nordic`, `pompom_beanie_pink`, `pompom_beanie_stripe`, `propeller`, `reindeer_antlers`, `ribbon`, `santa`, `shiitake`, `sombrero`, `straw_hat`, `tophat`, `traffic_cone`, `viking`, `wizard`, `xmas_tree_hat`

另外 `--headgear` 亦可設為 `none`（不佩戴頭飾，預設值），未計入以上 50 款計數。

另有**花系列頭飾**（18 款，`--headgear bloom_<名稱>`，不計入上述 50 款）：`bloom_leaf`（單葉）、`bloom_sprout`（雙葉）、經典五色 `bloom_red`、`bloom_blue`、`bloom_white`、`bloom_pink`、`bloom_purple`，以及 `bloom_sakura`（櫻花）、`bloom_sunflower`（向日葵）、`bloom_daisy`（雛菊）、`bloom_tulip`（鬱金香）、`bloom_morning_glory`（牽牛花）、`bloom_rose`（玫瑰）、`bloom_cosmos`（波斯菊）、`bloom_lotus`（蓮花）、`bloom_poppy`（罌粟花）、`bloom_hydrangea`（繡球花）、`bloom_pansy`（三色堇）。花長在頭頂的短莖上，僅用於預設體型（`--shape default`）。

### 3. 眼部配件 ID (`--eyewear`)
`none`, `glasses`, `round_glasses`, `monocle`, `monocle_left`

### 4. 腮紅樣式 ID
`oval`, `dots`, `hearts`, `lightning`, `stars`, `swirls`

### 5. 貓咪／惡魔系列 (`--shape cat` / `--shape devil`)
`--shape` 為獨立於 `--headgear` 的 CLI 參數，決定本體是預設章魚形 (`default`)、貓咪 (`cat`) 還是惡魔 (`devil`)。選定 `cat`/`devil` 後，`--headgear` 改用於指定下方的畫風/主題樣式 key，不再是第 2 節的頭部配件清單。

**貓咪系列 (`--shape cat`，5 家族 × 10 色 + starry 5 款 = 55 款)**
- 家族前綴（互不相容的畫風世代）：`cat_round_`、`cat_classic_`、`cat_mecha_`、`cat_crystal_`、`cat_fairy_`
- 10 色：`white`, `black`, `pink`, `blue`, `brown`, `yellow`, `calico`, `tiger`, `galaxy`, `floral`（例：`cat_round_black`, `cat_fairy_calico`）
- 星空 5 款（獨立於家族×色彩組合外）：`cat_starry_midnight`, `cat_starry_twilight`, `cat_starry_nebula`, `cat_starry_ocean`, `cat_starry_aurora`

**惡魔系列 (`--shape devil`，6 款)**
`devil_leopard`, `devil_fire`, `devil_steampunk`, `devil_crystal`, `devil_shadow`, `devil_galaxy`

### 6. 情緒 ID (`--mood`)
`base`, `happy`, `love`, `wink`, `surprised`, `thinking`, `angry`, `sad`, `excited`, `cool`, `sleepy`, `sleeping`, `embarrassed`

---

## 🐙 四、 核心物理約束 (Physical Constraints)

所有形象必須符合以下 **死鎖規範 (Visual Lock)**：
1. **無嘴靈魂 (Mouthless)**：底層代碼嚴禁出現任何嘴巴像素。
2. **絕對重心置中 (Absolute Centering)**：章魚球體重心鎖定在畫布 **(32, 32)**，本體垂直區間為 **18-46** 像素。
3. **強制腮紅 (Blush Mandatory)**：腮紅位置鎖定於眼睛中心點下方 6 像素處 (`ly+6`)。
4. **畫布規格 (64x64 Canvas)**：維持 64 像素規格，為頂部與側邊資產保留 18 像素的「呼吸空間」。
5. **眼部高光**：眼睛為半徑 2 像素圓形，高光點鎖定於 `(ex-1, ey-1)`。


