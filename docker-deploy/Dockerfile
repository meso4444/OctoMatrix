# 容器的 Python 版本必須和「建置技能快取的主機 python3」一致：技能的 local_libs 內有依 Python 版本
# 編譯的套件(如 sherpa-onnx)，主機建好的快取會被 COPY 進映像、agent_home 也從主機掛進來。
# 版本由 generate_config.py 產生 compose 時自動帶入(取主機 python3 的主.次版本)，不要寫死。
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

# 動態指定容器用戶名（預設: appuser，可在 build 時覆蓋）
ARG BUILD_USER=appuser
# 容器內使用者的 UID/GID 需要跟 host 端實際擁有 container_home/{instance} 的使用者一致，
# 否則 bind mount 進容器的 /home/{user} 會因為 UID 對不上被拒寫入（useradd 不指定 UID 時，
# 全新 image 裡一律固定拿到 1000，跟 host 端實際使用者的 UID 無關，這正是 host 端若不是
# UID 1000 的使用者在跑就會撞到權限問題的根因）
ARG BUILD_UID=1000
ARG BUILD_GID=1000

# 安裝系統工具（包括 gosu 用於降權）
RUN apt-get update && apt-get install -y \
    curl wget jq tmux procps git gnupg2 lsb-release sudo zstd e2fsprogs iputils-ping ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# 安裝 gosu（輕量級 sudo 替代品，用於正確降權）
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends gosu; \
    rm -rf /var/lib/apt/lists/*; \
    gosu nobody true

# 安裝 Node.js
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && \
    apt-get install -y nodejs

# 安裝 AI Agent CLIs
RUN npm install -g @google/gemini-cli @anthropic-ai/claude-code @openai/codex '@earendil-works/pi-coding-agent@>=1.0.0' && \
    echo "✅ AI CLI tools installed successfully" && \
    which gemini && which claude && which codex && which pi

# 安裝 agy CLI (Antigravity - 原生 binary，非 npm 套件)
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash && \
    cp ~/.local/bin/agy /usr/local/bin/agy && \
    chmod +x /usr/local/bin/agy && \
    echo "✅ agy CLI installed successfully" && \
    which agy

# 建立非 root 用戶（使用動態指定的用戶名與 UID/GID，確保跟 host 端 bind mount 進來的
# container_home/{instance} 目錄擁有者對得上；若剛好跟系統既有 GID 衝突就沿用該群組）
RUN groupadd -g $BUILD_GID $BUILD_USER 2>/dev/null || true && \
    useradd -m -u $BUILD_UID -g $BUILD_GID -s /bin/bash $BUILD_USER

# 【鏡像固化】只複製必要的生產代碼
RUN mkdir -p /app/octomatrix/docker-deploy/scripts

WORKDIR /app/octomatrix

# 安裝 Python 依賴
RUN pip install --no-cache-dir flask requests pyyaml apscheduler pillow discord.py slack-sdk websockets aiohttp cryptography

# 4. 複製核心原始碼與設定檔 (複製所需的最少檔案)
COPY config.py /app/octomatrix/
COPY octo_router.py /app/octomatrix/
COPY feed.py /app/octomatrix/
COPY play.py /app/octomatrix/
COPY telegram_gateway.py /app/octomatrix/
COPY discord_gateway.py /app/octomatrix/
COPY slack_socket_gateway.py /app/octomatrix/
COPY awake_manager.py /app/octomatrix/
COPY octo_reaper.py /app/octomatrix/
COPY auto_permission_responder.py /app/octomatrix/
COPY setup_agent_env.py /app/octomatrix/

# 5. 複製啟動與管理腳本
COPY start_octo_services.sh /app/octomatrix/
COPY status_octo_services.sh /app/octomatrix/
COPY stop_octo_services.sh /app/octomatrix/

# 6. 複製模板與規則
COPY message_templates.yaml /app/octomatrix/
COPY AGENT_PROTOCOL.md /app/octomatrix/
COPY agent_home_rules.md /app/octomatrix/
COPY agent_rule_gen_template.txt /app/octomatrix/

# 7. 複製 Tools 與 Skills
COPY tools/ /app/octomatrix/tools/
COPY skills/ /app/octomatrix/skills/

# 8. 預先編譯 Skills
ARG INSTANCE_NAME
# 將設定檔與萃取腳本複製到暫存區 (使用萬用字元避免不存在時報錯)
COPY docker-deploy/config.${INSTANCE_NAME}.yam[l] /tmp/config.yaml
COPY docker-deploy/extract_skill_deps.py /tmp/extract_skill_deps.py

RUN echo "⚙️ 動態解析與預先執行註冊 Skills 的依賴安裝腳本..." && \
    if [ -f "/tmp/config.yaml" ]; then \
        echo "📄 找到配置檔，開始解析..."; \
        python3 /tmp/extract_skill_deps.py /tmp/config.yaml /app/octomatrix/skills /tmp/dynamic_requirements.txt /tmp/dynamic_prebuild.sh; \
        if [ -f "/tmp/dynamic_requirements.txt" ] && [ -s "/tmp/dynamic_requirements.txt" ]; then \
            echo "🐍 發現 Python 依賴清單，正在安裝..."; \
            pip install --no-cache-dir -r "/tmp/dynamic_requirements.txt"; \
        fi; \
        if [ -f "/tmp/dynamic_prebuild.sh" ]; then \
            echo "🚀 執行技能的動態封裝與 OS 套件安裝腳本..."; \
            chmod +x "/tmp/dynamic_prebuild.sh"; \
            bash "/tmp/dynamic_prebuild.sh"; \
        fi; \
    else \
        echo "⚠️ 未找到 config.yaml，跳過特定技能依賴解析。"; \
    fi && \
    rm -f /tmp/config.yaml /tmp/extract_skill_deps.py /tmp/dynamic_requirements.txt /tmp/dynamic_prebuild.sh

# 複製容器入口腳本
COPY docker-deploy/scripts/entrypoint.sh /app/octomatrix/docker-deploy/scripts/

# 修正權限
RUN chown -R $BUILD_USER:$BUILD_USER /app && \
    chmod +x /app/octomatrix/docker-deploy/scripts/entrypoint.sh && \
    chmod +x /app/octomatrix/start_octo_services.sh && \
    chmod +x /app/octomatrix/status_octo_services.sh && \
    chmod +x /app/octomatrix/stop_octo_services.sh

CMD ["/app/octomatrix/docker-deploy/scripts/entrypoint.sh"]