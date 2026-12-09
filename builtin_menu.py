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
"""Generation of the built-in function buttons (the menu in config.yaml): shared by the interactive setup wizard (config_wizard.py) and the Docker config generator (docker-deploy/generate_config.py),
so both produce the same set of buttons. Pure functions; no config file is read or written."""


def build_builtin_menu(agents, opts):
    """Built-in function buttons whose order, text, commands and prompts are aligned with core's provision_agent_config.build_menu (one row of wake-up, manual, awake tasks and Octo status;
    one row of reshape avatar, feed and play). Differences: deep-sea energy exists only in core, not here; the blessing card has not been ported, so there is no blessing-card button;
    the optional buttons that only public has (generic switch, state capture, health check, interrupt) come last and can each be turned off. Returns a list of Rows, at most 4 buttons per Row."""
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
        switch_items.append({"label": "🔄 Switch Agent", "command": "/switch {input}", "prompt": "Enter the name of the Agent to switch to:"})
    if opts.get("agent_action_buttons", True):
        for agent in agents:
            name = agent.get("name")
            if name:
                switch_items.append({"label": f"🐙 Wake {name}", "command": f"/switch {name}"})
    if switch_items:
        append_to_menu(switch_items)

    if opts.get("system_buttons", True):
        append_to_menu([
            {"label": "☀️ Wake Up", "command": "/fix {input}", "prompt": "Enter the name of the Octo to restart:"},
            {"label": "📖 Help", "command": "/help"},
            {"label": "⏰ Awake Tasks", "command": "/awake_list"},
            {"label": "🌊 Octo Status", "command": "/status"},
        ])

    feature_items = []
    if opts.get("avatar_renew_button", True):
        feature_items.append({
            "label": "🎭 Reshape Avatar", "command": "/avatar_renew {input}",
            "prompt": "Describe the visual appearance and personality traits you want for this Agent\n(you can also type list to view backup history, restore <number> to restore an old avatar, or abort to cancel a renewal in progress and restore the previous one):",
        })
    if opts.get("feed_play_buttons", True):
        import feed, play
        feature_items.append({"label": "🍮 Feed", "command": "/feed {input}", "prompt": f"What would you like to feed Octo? Enter a number: {feed.menu_text()}"})
        feature_items.append({"label": "🎈 Play", "command": "/play {input}", "prompt": f"What would you like to play with Octo? Enter a number: {play.menu_text()}"})
    if feature_items:
        append_to_menu(feature_items)

    if opts.get("debug_buttons", True):
        append_to_menu([
            {"label": "📸 Capture Status", "command": "/capture {input}", "prompt": "Enter the name of the Agent whose state to capture:"},
            {"label": "🔍 Health Check", "command": "/inspect {input}", "prompt": "Enter the name of the Agent to inspect:"},
            {"label": "🛑 Interrupt", "command": "/interrupt"},
        ])
    return menu
