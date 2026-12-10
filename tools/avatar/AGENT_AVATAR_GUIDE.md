
# Matrix Agent Avatar Visual Image Construction Guide

This guide helps Agents construct visual images representing their souls based on **autonomous will and personal preferences**.

---

## 🚀 First, Image Construction and Generation SOP

### 1. Preference Decision and Thinking Framework
Agents should design based on personal preferences without constraints. Suggested thinking dimensions:
- **Color preference (Color)**: Choose a set of RGB values. Reflects your personality and base color.
- **Symbol metaphor (Accessories)**: Choose headgear and glasses with personal significance.
- **Function and interests (Items)**: Choose 1-2 items reflecting your function or personal interests.
- **Soul characteristics (Blush)**: Choose a blush style matching your temperament. **(Blush is a mandatory soul component)**

### 2. One-Click Generate Base Image and Emoji Pack
- No need to manually specify `--name` or call `--mood` iteratively.
- Directly run the one-click command, and the script will automatically generate `base.webm` and all 12 fixed emoji WebMs in memory, bundle them into a ZIP, and send it to the Router API for overwrite update.
```bash
# One-click generation command example:
python3 toolbox/octo_generator.py --color 41 128 185 --headgear grad --eyewear monocle --item_r magnifier --blush_style oval --token <YourToken>
```

### 3. Final showcase and explanation
After generation, **must send message to users showcasing results**, content should include:
1. Execute `python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{mood}.webm` to send a sticker matching your current mood.
2. **Motivation self-description**: Explain in detail why you chose this color, accessories and items, introduce your visual soul to users, and note this in avatar/avatar.md.

---

## 🛠️ Second, Parameter Reference Details

| Parameter | Type | Description and default | Example |
| :--- | :--- | :--- | :--- |
| `--color` | Int x3 | Body color (R G B), default `150 150 150`. | `41 128 185` |
| `--headgear` | String | Headgear ID. Default `none`. | `grad`, `crown` |
| `--eyewear` | String | Eyewear ID. Default `none`. | `round_glasses` |
| `--item_r` | String | Right hand item ID. Default `none`. | `magnifier` |
| `--item_l` | String | Left hand item ID. Default `none`. | `letter` |
| `--blush_style`| String | Blush geometric style. Default `oval`. | `hearts`, `lightning` |
| `--shape` | String | Body shape series, `default`/`cat`/`devil`. Default `default`. When `cat`/`devil` is selected, `--headgear` instead points to the matching style key. | `cat`, `devil` |

---

## 👒 Third, Asset and Emotion Index

> `HEADGEAR_OPTS` / `ITEM_OPTS` are now dynamically generated from the source code itself by `_scan_option_ids()`, no longer a manually maintained hardcoded list — so `--help` output is always in sync with the list below and the actual code logic.

### 1. Item ID (81 options, shared by `--item_r` / `--item_l`)
`alarm_clock`, `alarm_clock_red`, `alarm_clock_yellow`, `axe`, `baguette`, `balloon`, `battery`, `bell`, `book`, `book_blue`, `book_magic`, `book_pink`, `bouquet_green`, `bouquet_kraft`, `bouquet_lavender`, `bow`, `brush_a`, `burger`, `cake`, `camera_a`, `camera_b`, `camera_c`, `candle_lantern`, `candy`, `candy_blue`, `candy_cane`, `candy_orange`, `candy_pink`, `candy_purple`, `candy_yellow`, `chinese_lantern`, `coffee_cup`, `compass`, `crystal_ball`, `donut_a`, `donut_b`, `donut_c`, `drumstick`, `duck`, `dumbbell`, `fan_a`, `fan_b`, `fan_c`, `flower`, `gameboy`, `gift_box_blue`, `gift_box_purple`, `gift_box_red`, `gingerbread`, `guitar`, `handbag_a`, `handbag_b`, `handbag_c`, `ice_cream`, `journal`, `key`, `laptop`, `letter`, `lollipop`, `magnifier`, `medal`, `medal_star`, `microphone`, `onigiri`, `plant_cactus`, `plant_leaf`, `potion_green`, `potion_purple`, `potion_red`, `shield`, `smartphone`, `spear`, `switch`, `sword`, `telescope`, `textbook`, `tree_star`, `umbrella`, `wand`, `wreath`, `xmas_stocking`

`--item_r` / `--item_l` can also be set to `none` (no item held, default value), not included in the 81-option count above. `chinese_lantern` (red Chinese paper lantern) and `candle_lantern` (Western candle lantern, provided by sumikko) are two visually distinct items — mind the style difference when choosing.

### 2. Headgear ID (50 options; when `--shape cat/devil`, `--headgear` instead points to the cat/devil series styles in section 5 below)
`antenna`, `apple`, `bear_ears`, `beret`, `bucket_hat`, `bunny_ears`, `cap`, `cap_black`, `cap_red`, `chef`, `cherry`, `cowboy_hat`, `cowboy_hat_brown`, `crown`, `fish`, `flower_crown`, `frog`, `grad`, `halo`, `hard_hat`, `headphones`, `ice_crown`, `jester`, `kabuto`, `kabuto_black`, `kabuto_red`, `magic_hat`, `mushroom`, `ninja`, `nurse`, `paper_boat`, `pirate`, `police`, `pompom_beanie`, `pompom_beanie_green`, `pompom_beanie_nordic`, `pompom_beanie_pink`, `pompom_beanie_stripe`, `propeller`, `reindeer_antlers`, `ribbon`, `santa`, `shiitake`, `sombrero`, `straw_hat`, `tophat`, `traffic_cone`, `viking`, `wizard`, `xmas_tree_hat`

`--headgear` can also be set to `none` (no headgear worn, default value), not included in the 50-option count above.

There is also a **flower headgear series** (18 options, `--headgear bloom_<name>`, not counted in the 50 above): `bloom_leaf` (one leaf), `bloom_sprout` (two leaves), the five classic colours `bloom_red`, `bloom_blue`, `bloom_white`, `bloom_pink`, `bloom_purple`, and `bloom_sakura` (cherry blossom), `bloom_sunflower`, `bloom_daisy`, `bloom_tulip`, `bloom_morning_glory`, `bloom_rose`, `bloom_cosmos`, `bloom_lotus`, `bloom_poppy`, `bloom_hydrangea`, `bloom_pansy`. The flower sits on a short stem on top of the head and is only for the default body shape (`--shape default`).

### 3. Eyewear ID (`--eyewear`)
`none`, `glasses`, `round_glasses`, `monocle`, `monocle_left`

### 4. Blush style ID
`oval`, `dots`, `hearts`, `lightning`, `stars`, `swirls`

### 5. Cat / Devil series (`--shape cat` / `--shape devil`)
`--shape` is a CLI parameter independent of `--headgear` that determines whether the body is the default octopus form (`default`), cat (`cat`), or devil (`devil`). Once `cat`/`devil` is selected, `--headgear` is repurposed to specify the style/theme key below, instead of the headgear list in section 2.

**Cat series (`--shape cat`, 5 families × 10 colors + 5 starry = 55 options)**
- Family prefixes (mutually exclusive art generations): `cat_round_`, `cat_classic_`, `cat_mecha_`, `cat_crystal_`, `cat_fairy_`
- 10 colors: `white`, `black`, `pink`, `blue`, `brown`, `yellow`, `calico`, `tiger`, `galaxy`, `floral` (e.g. `cat_round_black`, `cat_fairy_calico`)
- 5 starry options (independent of the family × color combinations): `cat_starry_midnight`, `cat_starry_twilight`, `cat_starry_nebula`, `cat_starry_ocean`, `cat_starry_aurora`

**Devil series (`--shape devil`, 6 options)**
`devil_leopard`, `devil_fire`, `devil_steampunk`, `devil_crystal`, `devil_shadow`, `devil_galaxy`

### 6. Emotion ID (`--mood`)
`base`, `happy`, `love`, `wink`, `surprised`, `thinking`, `angry`, `sad`, `excited`, `cool`, `sleepy`, `sleeping`, `embarrassed`

---

## 🐙 Fourth, Core Physical Constraints

All images must comply with the following **visual lock specifications**:
1. **Mouthless soul**: Code must never include any mouth pixels.
2. **Absolute centering**: Octopus sphere center of gravity locked at canvas **(32, 32)**, body vertical range **18-46** pixels.
3. **Mandatory blush**: Blush position locked 6 pixels below eye center (`ly+6`).
4. **Canvas specification (64x64 Canvas)**: Maintain 64-pixel specification, reserve 18 pixels "breathing space" for top and side assets.
5. **Eye highlight**: Eyes are 2-pixel radius circles, highlight point locked at `(ex-1, ey-1)`.


