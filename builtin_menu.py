#!/usr/bin/env python3
# Copyright 2026 meso4444
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""內建功能鍵(config.yaml 的 menu)的產生:互動設定精靈(config_wizard.py)與 Docker 設定產生器(docker-deploy/generate_config.py)共用,
兩邊產出同一組按鈕。純函式,不讀寫任何設定檔。"""


def build_builtin_menu(agents, opts):
    """內建功能鍵,順序、文字、指令與提示與 core 的 provision_agent_config.build_menu 對齊(醒醒、說明書、喚醒任務、奧可托狀態一列;
    重塑形象、餵食、玩耍一列)。差異:深海能量只有 core 有,這裡沒有;祝福卡尚未移植,所以沒有祝福卡鍵;
    public 另有的選配鍵(通用切換、狀態擷取、健檢、中斷)接在最後,各自可關。回傳 Row 清單,每 Row 最多 4 顆。"""
    menu = []

    def append_to_menu(items):
        row = []
        for item in items:
            row.append(item)
            if len(row) == 4:
                menu.append(row)
                row = []
        if row:
            menu.append(row)

    switch_items = []
    if opts.get("switch_generic", False):
        switch_items.append({"label": "🔄 切換 Agent", "command": "/switch {input}", "prompt": "請輸入要切換的 Agent 名稱:"})
    if opts.get("agent_action_buttons", True):
        for agent in agents:
            name = agent.get("name")
            if name:
                switch_items.append({"label": f"🐙 喚醒 {name}", "command": f"/switch {name}"})
    if switch_items:
        append_to_menu(switch_items)

    if opts.get("system_buttons", True):
        append_to_menu([
            {"label": "☀️ 醒醒", "command": "/fix {input}", "prompt": "請輸入要醒醒的奧可托名稱:"},
            {"label": "📖 說明書", "command": "/help"},
            {"label": "⏰ 喚醒任務", "command": "/awake_list"},
            {"label": "🌊 奧可托狀態", "command": "/status"},
        ])

    feature_items = []
    if opts.get("avatar_renew_button", True):
        feature_items.append({
            "label": "🎭 重塑形象", "command": "/avatar_renew {input}",
            "prompt": "請描述您期望的 Agent 視覺形象與性格特徵\n（也可輸入 list 查看歷史備份，restore <編號> 還原舊形象，或 abort 取消正在進行的重塑並還原）:",
        })
    if opts.get("feed_play_buttons", True):
        import feed, play
        feature_items.append({"label": "🍮 餵食", "command": "/feed {input}", "prompt": f"想餵奧可托吃什麼？請輸入編號：{feed.menu_text()}"})
        feature_items.append({"label": "🎈 玩耍", "command": "/play {input}", "prompt": f"想和奧可托玩什麼？請輸入編號：{play.menu_text()}"})
    if feature_items:
        append_to_menu(feature_items)

    if opts.get("debug_buttons", True):
        append_to_menu([
            {"label": "📸 狀態擷取", "command": "/capture {input}", "prompt": "請輸入要擷取狀態的 Agent 名稱:"},
            {"label": "🔍 健檢", "command": "/inspect {input}", "prompt": "請輸入要檢查的 Agent 名稱:"},
            {"label": "🛑 中斷", "command": "/interrupt"},
        ])
    return menu
