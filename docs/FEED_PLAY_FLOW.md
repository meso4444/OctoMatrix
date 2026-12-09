# Feed / Play Script Trigger Flow

Feed and Play are two independent features. Each has its own module, parameters, prompt, router handler and asset generator. The two sides are symmetric: where a diagram names a feed file, swap `feed` for `play` to get the play equivalent.

## 1. File Roles Overview (in time order: when assets are generated, when they are used)

Avatar assets are generated in "Phase A" only (A1: the moods come first; A2: the feed/play assets are completed in batches in the background). In Phase B, pressing Feed/Play just picks up existing files; nothing is generated. One diagram per phase, each independent.

### Phase 0: Install time (once)

```mermaid
flowchart LR
    C1["setup_agent_env.py<br/>copies generators and asset scripts"] --> C2["config_wizard.py<br/>builds the Feed and Play buttons"]
```

### Phase A: Generate assets (on creation or Reshape Avatar; moods first, feed/play completed in batches in the background)

```mermaid
flowchart TD
    A1["Trigger: new Octo or /avatar_renew"]
    A2["Octo runs octo_generator.py"]
    A3["Stage 1: foreground produces 13 webm moods base + 12<br/>about 5 s, uploaded with the Token, router unpacks and issues a stage ticket"]
    A4["Generator starts a background process and exits at once; the Octo carries on replying to the user"]
    A5["Stage 2: background, one item per batch, 16 batches feed 8 + play 8<br/>nice 19, pinned to one CPU, uploads food/ toy/ with the ticket"]
    A6["All items of a pack present: router sends the user a system message directly"]
    A1 --> A2
    A2 --> A3
    A3 --> A4
    A4 --> A5
    A5 --> A6
```

### Phase B: Runtime (each Feed or Play press; only picks up existing files, no generation)

```mermaid
flowchart TD
    B1["User presses Feed or Play and enters a number"]
    B2["telegram_gateway.py forwards to octo_router.py"]
    B3["feed.py / play.py count and cooldown"]
    B4["Send the existing sticker from avatar/"]
    B5["config.py prompt injected into the Octo"]
    B1 --> B2
    B2 --> B3
    B3 --> B4
    B4 --> B5
```

## 2. From Button Press to Octo Reply (main runtime chain)

```mermaid
sequenceDiagram
    participant U as User (Telegram)
    participant G as telegram_gateway.py
    participant R as octo_router.py
    participant M as feed.py / play.py
    participant C as config.py
    participant A as Octo (agent in tmux)

    U->>G: Press 🍮 Feed (or 🎈 Play)
    G->>R: Forward button text
    R->>U: Store command in USER_STATES, reply with prompt (enter a number + menu_text)
    U->>G: Enter number
    G->>R: Forward number
    R->>R: Build /feed number → _handle_feed
    alt Blocked (GHOST rotation / fix)
        R->>U: Same blocked reply as a normal message (awakening deep sea echoes, with sticker); not counted, not injected
    else Not blocked
        R->>M: get_item(number)
        alt Invalid number
            R->>U: Enter an item number: menu_text
        else Assets missing (no files in avatar/food)
            R->>U: Run /avatar_renew first
        else tmux window missing
            R->>U: Window is not available right now, try again later (not counted)
        else Valid
            R->>M: try_count (flock, avatar_state/*_count.txt)
            M-->>R: status (ok / cooldown / full) + count
            alt ok (passed, count +1)
                R->>U: Send item sticker (avatar/food/{id}.webm)
                R->>M: pick_overlay_rel (random happy/excited/love)
                R->>C: get_feed_prompt(ok, count, item, overlay)
                R->>A: injector.inject(SOP prompt)
                A->>U: Send overlay emoji sticker + a happy reply
            else cooldown (cooling down, not counted, no item sticker)
                R->>C: get_feed_prompt(cooldown, count)
                R->>A: injector.inject(SOP prompt)
                A->>U: Gently ask the user to come back later
            else full (daily limit reached, not counted, no item sticker)
                R->>C: get_feed_prompt(full, count)
                R->>A: injector.inject(SOP prompt)
                A->>U: Gently ask the user to come back tomorrow
            end
        end
    end
```

## 3. Counting Logic (try_count in feed.py / play.py)

```mermaid
flowchart TD
    S["try_count starts"] --> L["flock avatar_state/.feed.lock"]
    L --> R["Read feed_count.txt"]
    R --> D{"File mtime is today?"}
    D -- No / missing / corrupt --> Z["Treat as 0"]
    D -- Yes --> N["n = number in file"]
    Z --> F
    N --> F{"n reached daily_limit?"}
    F -- Yes --> FULL["Return full, no write"]
    F -- No --> CD{"n in cooldown_counts<br/>and less than cooldown_sec since last?"}
    CD -- Yes --> COOL["Return cooldown, no write"]
    CD -- No --> W["Write tmp, os.replace, utime<br/>return ok, n+1"]
```

## 4. Asset Generation Chain (/avatar_renew)

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant R as router
    participant A as Octo (Agent)
    participant G as octo_generator.py foreground
    participant B as octo_generator.py --stage2 background

    U->>R: /avatar_renew
    R->>R: create a 15-minute one-time token
    R->>A: inject AVATAR_RENEW_PROMPT
    A->>G: run toolbox/octo_generator.py --token
    Note over G: pinned to one CPU, stage 1: base + 12 moods (about 5 s)
    G->>R: POST /api/internal/avatar/update + token
    R->>R: check token (burned) / back up old avatar (once only) / clear old food toy / unpack
    R-->>G: success + stage_ticket
    G->>B: start background process (new session, output to a log)
    G-->>A: moods updated, assets generating in the background, exit 0
    A-->>U: reply with the appearance update result
    loop 16 batches, one item each (standalone + 3 mood overlays)
        Note over B: nice 19, pinned to one CPU, base re-rendered from the real avatar
        B->>R: POST /api/internal/avatar/stage + ticket
        R->>R: check ticket/path/size/batch count, atomic write (standalone file last), extend expiry 10 min
        opt all standalone files of a pack present and not yet notified this round
            R-->>U: system message: feed (or play) assets are ready
        end
    end
    B->>R: last batch final=1
    R->>R: destroy ticket
```

- While generating, pressing a not-yet-ready item makes the router reply "assets are still slowly taking shape" (a valid ticket exists); only with no ticket and a missing file does it reply "please run /avatar_renew first".
- Generator processes (any Agent, stage 1 and 2) pin themselves to the same single CPU at start-up, so several Agents creating avatars at once structurally cannot exceed 1 core in total; stage 2 additionally runs at nice 19.
- An old-version generator (zip still containing food/ toy/) is unpacked as a whole package by the router as before, with no ticket issued.

## 5. Install and Menu Creation

```mermaid
flowchart TD
    START["start_octo_services.sh"] --> SE["setup_agent_env.py --all"]
    SE --> D1["Create avatar/food, avatar/toy, avatar_state<br/>chmod 755"]
    SE --> D3["Copy octo_generator_feed.py _play.py to toolbox<br/>(feed.py / play.py are not copied: router only)"]
    SE --> D4["Copy octo_item_engine.py and octo_items/ to toolbox"]
    PV["config_wizard.py (menu management)"] --> BTN["build_menu: 🍮 Feed, 🎈 Play<br/>prompt includes feed.menu_text / play.menu_text"]
    BTN --> YAML["config.yaml menu"]
    YAML --> CM["config.CUSTOM_MENU"]
    CM --> MENU["/menu and button keyboard"]
    CM --> ROUTE["router matches button text → /feed {input}"]
```

## 6. Parameter Sources

| Parameter | Source | Default | Used by |
|---|---|---|---|
| FEED_DAILY_LIMIT / FEED_COOLDOWN_SEC / FEED_COOLDOWN_COUNTS | config.yaml `feed:` | 9 / 3600 / [3,6] | _handle_feed → feed.try_count, get_feed_prompt |
| PLAY_DAILY_LIMIT / PLAY_COOLDOWN_SEC / PLAY_COOLDOWN_COUNTS | config.yaml `play:` | 9 / 3600 / [3,6] | _handle_play → play.try_count, get_play_prompt |

## 7. Asset Inventory (produced at once by generate_all_avatars, 77 webm in total)

| Category | Path | Count | List |
|---|---|---|---|
| Base moods | avatar/base.webm, avatar/emojis/ | 13 | base, happy, love, wink, surprised, thinking, angry, sad, excited, cool, sleepy, sleeping, embarrassed |
| Feed | avatar/food/ | 32 | pudding, dango, drink (Boba Milk Tea), shrimp (Fried Shrimp), watermelon, fries, strawberry, apple, 4 each: {id}.webm, {id}_eat_happy, {id}_eat_excited, {id}_eat_love |
| Play | avatar/toy/ | 32 | bubbles, sailboat, pinwheel, paperplane (Paper Plane), train (Toy Train), blocks, bounceball (Bouncy Ball), xylophone, 4 each: {id}.webm, {id}_play_happy, {id}_play_excited, {id}_play_love |

13 + 32 + 32 = 77. Feed and Play together account for 64.

## 8. Adding items and backfilling existing users
- Adding an item: add a standard module to tools/avatar/octo_items/ (interface in octo_items/__init__.py) and add its ID to IDS in octo_items/__init__.py (the single source of the item list and file-name rules), and register its number and name in ITEMS in feed.py / play.py (at load time the ITEMS IDs are checked against IDS and a mismatch raises an error); buttons and menus follow ITEMS automatically. The original demo scripts are not shipped in core; they live in OctoFriends under avatar_designing/item_reference/.
- Items that pass behind the avatar (e.g. a paper plane orbiting the head) return (back, front) from overlay(fi); when overlaying, back goes behind the avatar and front goes over it.
- Existing users do not need /avatar_renew: after upgrading run tools/avatar/octo_avatar_backfill.py (--agent NAME or --all, optionally --dry-run). It only fills in missing food / toy webm files and never overwrites existing ones by default (with --overwrite every item file is regenerated and replaced, keeping the old file as .bak); base frames come from decoding the user's existing emojis/happy, excited and love .webm, so no avatar parameters are needed.
- Interaction prompts are the light version (no full SOP): send one sticker + one text via matrix_notifier, reply within 200 characters.

## 9. Item code layout (tools/avatar/)
```
feed.py / play.py            router only: ITEMS numbers and display names, counting/cooldown, overlay picking; file-name rules and IDs come from octo_items (not copied to the Agent)
tools/avatar/
├─ octo_item_engine.py       shared engine: upscale, VP9 encode, sinking animation, mood timeline, crumbs, sparkles, three-bite eating, overlay onto the avatar, file-building flow
├─ octo_generator_feed.py    thin wrapper: build_feed_files -> engine build_item_files
├─ octo_generator_play.py    thin wrapper: build_play_files -> engine build_item_files
├─ octo_avatar_backfill.py   fill in missing files for existing users (--dry-run / --overwrite)
└─ octo_items/               __init__.py: IDS, LAYOUT, MOODS, file-name rules (single source of the item list and file-name rules, pure data)
                             one standard module per item (alone / overlay / ID / KIND / SINK)
   ├─ Feed: pudding dango drink shrimp watermelon fries strawberry apple
   └─ Play: bubbles sailboat pinwheel paperplane train blocks bounceball xylophone
```
Item modules hold only the drawing and its parameters; changing encoding, animation helpers or the overlay method touches octo_item_engine.py only.
