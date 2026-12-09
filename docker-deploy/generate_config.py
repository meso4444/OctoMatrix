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

"""
Configuration Generator for OctoMatrix
生成實例特定的配置檔案（docker-compose、config.yaml 等）
"""

import sys
import yaml
import os

def generate_docker_compose(instance, user, script_dir, router_port=12210):
    """根據模板生成完整的 docker-compose 檔案"""
    environment = [
        f"INSTANCE_NAME={instance}",
        f"APP_USER={user}",
        "ROUTER_HOST=0.0.0.0",
        "TELEGRAM_GATEWAY_HOST=0.0.0.0",
        f"ROUTER_PORT={router_port}",
        "TZ=${TZ:-Asia/Taipei}",
        # Octo App 的執行期資料(VM 靜態金鑰、裝置白名單、聊天歷史)必須放在會保留的位置:
        # 容器重建後金鑰若重生,App 釘住的 VM 公鑰會對不上而拒絕連線。container_home 以 volume 掛載,所以放在容器使用者家目錄下。
        f"OCTO_APP_STATE_DIR=/home/{user}/octo_app_state"
    ]
    # macOS host 上 agent_credential_wizard.sh 會透過 claude setup-token 把長效 token
    # 存成這個檔案（macOS的Claude Code憑證存在Keychain，跟容器需要的檔案式認證不相容），
    # 若存在就注入 CLAUDE_CODE_OAUTH_TOKEN 環境變數繞開 Keychain 這條路。
    claude_token_file = os.path.join(script_dir, f"claude.token.{instance}")
    if os.path.isfile(claude_token_file):
        with open(claude_token_file, "r", encoding="utf-8") as f:
            claude_token = f.read().strip()
        if claude_token:
            # docker-compose 會對 compose 檔案裡的每個字串值做 ${VAR} 插值（本檔
            # 上面的 TZ=${TZ:-Asia/Taipei} 就是刻意利用這個機制），若 token 裡剛好
            # 帶有字面的 $ 字元，會被誤判成變數參照而被靜默替換掉，導致寫入容器的
            # token 被截斷/損毀。用 $$ 跳脫成字面 $，docker-compose 才不會誤解析。
            environment.append(f"CLAUDE_CODE_OAUTH_TOKEN={claude_token.replace('$', '$$')}")
    return {
        "services": {
            "bot": {
                "build": {
                    "context": "../",
                    "dockerfile": "docker-deploy/Dockerfile",
                    "args": {
                        "BUILD_USER": user,
                        "BUILD_UID": os.getuid(),
                        "BUILD_GID": os.getgid(),
                        "INSTANCE_NAME": instance,
                        # 與主機建技能快取用的 python3 同版本(見 Dockerfile 開頭說明)
                        "PYTHON_VERSION": f"{sys.version_info.major}.{sys.version_info.minor}"
                    }
                },
                "container_name": f"octo_{instance}-bot",
                "restart": "unless-stopped",
                "environment": environment,
                "volumes": [
                    "../agent_home:/app/octomatrix/agent_home",
                    f"./container_home/{instance}:/home/{user}",
                    f"./.env.{instance}:/app/octomatrix/.env",
                    f"./config.{instance}.yaml:/app/octomatrix/config.yaml",
                    f"./awake.{instance}.yaml:/app/octomatrix/awake.yaml"
                ],
                "dns": ["8.8.8.8", "8.8.4.4"],
                "networks": [f"telegram_net_{instance}"]
            }
        },
        "networks": {
            f"telegram_net_{instance}": {
                "driver": "bridge",
                "name": f"telegram_net_{instance}"
            }
        }
    }

def _default_menu(agents):
    """內建功能鍵(醒醒、說明書、喚醒任務、奧可托狀態、重塑形象、餵食、玩耍,加各 Agent 的切換鍵),與 config_wizard 的「自動生成內建功能鍵」預設答案相同。"""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # 專案根目錄:builtin_menu.py、feed.py、play.py
    from builtin_menu import build_builtin_menu
    return build_builtin_menu(agents, {"switch_generic": True, "debug_buttons": True})


def generate_config(instance, data, telegram_gateway_port=11440, router_port=12210):
    """生成實例配置 yaml（完整結構）"""
    agents = []
    if data:
        for entry in data.split('|||'):
            p = entry.split(':')
            if len(p) >= 4:
                agent_dict = {
                    "name": p[0],
                    "engine": p[1],
                    "usecase": p[2],
                    "description": p[3]
                }
                if len(p) >= 5 and p[4]:
                    agent_dict["model"] = p[4]
                agents.append(agent_dict)

    # 取得預設 Agent 名稱（第一個 Agent）
    default_agent = agents[0]["name"] if agents else ""

    return {
        "server": {
            "host": "127.0.0.1",
            "telegram_gateway_port": telegram_gateway_port
        },
        "router": {
            "host": "127.0.0.1",
            "port": router_port
        },
        "agents": agents,
        "default_active_agent": default_agent,
        "matrix_username": user,
        "octo_cyberbrain": {
            "ghost_check_interval_sec": 60,
            "ghost_compression_threshold_kb": 70,
            "ghost_long_term_compression_limit": 12,
            "ghost_awake_context_depth": 20
        },
        "image_processing": {
            "temp_dir_name": "images_temp"
        },
        "tmux": {
            "session_name": f"ai_{instance}"
        },
        "menu": _default_menu(agents)
    }

if __name__ == "__main__":
    if len(sys.argv) < 5:
        print("Usage: generate_config.py <mode> <instance> <agents_data> <script_dir> [telegram_gateway_port] [user] [router_port]")
        sys.exit(1)

    mode = sys.argv[1]
    instance = sys.argv[2]
    data = sys.argv[3]
    script_dir = sys.argv[4]

    telegram_gateway_port = 11440
    user = os.environ.get('USER', 'appuser')
    router_port = 12210

    # 解析可選參數
    if len(sys.argv) >= 6:
        try:
            telegram_gateway_port = int(sys.argv[5])
        except (ValueError, IndexError):
            pass

    if len(sys.argv) >= 7:
        user = sys.argv[6]

    if len(sys.argv) >= 8:
        try:
            router_port = int(sys.argv[7])
        except (ValueError, IndexError):
            pass

    # 生成配置
    if mode == "compose":
        compose = generate_docker_compose(instance, user, script_dir, router_port)
        output_file = os.path.join(script_dir, f"docker-compose.{instance}.yml")
        with open(output_file, "w", encoding="utf-8") as f:
            yaml.dump(compose, f, allow_unicode=True, default_flow_style=False)
        print(f"✅ Generated: {output_file}")

    elif mode == "config":
        config = generate_config(instance, data, telegram_gateway_port, router_port)
        output_file = os.path.join(script_dir, f"config.{instance}.yaml")

        # 生成包含註解的 YAML（用字符串模板）
        agents_yaml = yaml.dump({"agents": config["agents"]}, allow_unicode=True, default_flow_style=False)
        menu_yaml = yaml.dump({"menu": config["menu"]}, allow_unicode=True, default_flow_style=False)

        config_content = f"""# ==========================================
# OctoMatrix 配置檔案
# ==========================================

# 🌐 伺服器與網路設定
server:
  host: {config['server']['host']}
  telegram_gateway_port: {config['server']['telegram_gateway_port']}
router:
  host: {config['router']['host']}
  port: {config['router']['port']}

# [1] 🤖 Octo AI Agents 配置
{agents_yaml}
# 預設啟動時活躍的 Agent 名稱
default_active_agent: "{config['default_active_agent']}"

# [3] 🤝 協作群組 (Collaboration Groups)
# 組內成員會自動建立雙向互連 (Full Mesh) 的軟連結
collaboration_groups: []

# [5] 🎮 自定義選單 (Custom Menu)
{menu_yaml}
# [4] 🧠 電子腦參數設定 (Cyberbrain)
octo_cyberbrain:
  ghost_check_interval_sec: {config['octo_cyberbrain']['ghost_check_interval_sec']}
  ghost_compression_threshold_kb: {config['octo_cyberbrain']['ghost_compression_threshold_kb']}
  ghost_long_term_compression_limit: {config['octo_cyberbrain']['ghost_long_term_compression_limit']}
  ghost_awake_context_depth: {config['octo_cyberbrain']['ghost_awake_context_depth']}

# [2] 🪟 tmux 設定
tmux:
  session_name: "{config['tmux']['session_name']}"
"""

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(config_content)
        print(f"✅ Generated: {output_file}")

    else:
        print(f"❌ Unknown mode: {mode}")
        sys.exit(1)
