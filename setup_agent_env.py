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

# setup_agent_env.py
# 負責初始化 Agent 的家目錄結構與協作連結

import os
import sys
import argparse
import time
import yaml
import shutil
import subprocess

# 定義路徑
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, 'config.yaml')
AGENT_HOME_BASE = os.path.join(BASE_DIR, 'agent_home')
TEMPLATES_DIR = BASE_DIR

def safe_copy(src, dst, script_dir):
    if os.path.exists(src):
        subprocess.run(['rm', '-f', dst], check=False)
        subprocess.run(['cp', src, dst], check=True)
        filename = os.path.basename(dst)
        if dst.endswith('.py') or dst.endswith('.sh'):
            subprocess.run(['chmod', '755', dst], check=False)
        elif filename in ['GEMINI.md', 'CLAUDE.md', 'AGENT.md']:
            subprocess.run(['chmod', '666', dst], check=False)
        else:
            subprocess.run(['chmod', '644', dst], check=False)
        # 記錄系統派發的檔案路徑
        list_path = os.path.join(script_dir, 'agent_home', '.system_distributed_files.txt')
        with open(list_path, 'a') as list_file:
            list_file.write(dst + '\n')

def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(f"❌ 錯誤: 找不到設定檔 {CONFIG_PATH}")
        sys.exit(1)
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

def setup_agent_dirs(agent_config, script_dir):
    """建立單一 Agent 的目錄結構與拷貝靜態腳本"""
    agent_name = agent_config['name']
    home = os.path.join(AGENT_HOME_BASE, agent_name)
    
    # 定義所有需要建立且賦予初始權限的子目錄
    subdirs = [
        'toolbox', 
        'knowledge', 
        'my_shared_space', 
        'downloads_temp', 
        'project', 
        'skillbox', 
        'octo_cyberbrain', 
        'octo_cyberbrain/ghost', 
        'octo_cyberbrain/shell', 
        'avatar', 
        'avatar/emojis',
        'avatar/food',
        'avatar/toy',
        'avatar_state'
    ]
    
    # 建立主目錄並賦權
    os.makedirs(home, exist_ok=True)
    subprocess.run(['chmod', '1777', home], check=False)
    
    # 迴圈處理所有子目錄的創建與賦權
    for d in subdirs:
        path = os.path.join(home, d)
        os.makedirs(path, exist_ok=True)
        if d in ['avatar', 'avatar/emojis', 'avatar/food', 'avatar/toy', 'avatar_state']:
            subprocess.run(['chmod', '755', path], check=False)
        elif d == 'downloads_temp':
            # 不設 sticky bit：telegram/discord/slack gateway 下載的檔案擁有者是
            # 啟動服務的系統使用者，Agent 需要能刪除/搬移自己收到的檔案，若保留
            # sticky bit 會被 Linux 核心擋下（只有檔案擁有者、目錄擁有者或 root
            # 能在 sticky 目錄刪除他人檔案）。
            subprocess.run(['chmod', '777', path], check=False)
        else:
            subprocess.run(['chmod', '1777', path], check=False)

    cyber_tools_dir = os.path.join(script_dir, 'tools', 'cyberbrain')
    if os.path.exists(cyber_tools_dir):
        for item in os.listdir(cyber_tools_dir):
            if item.endswith('.py') or item.endswith('.md'):
                src = os.path.join(cyber_tools_dir, item)
                dst = os.path.join(home, 'octo_cyberbrain', item)
                safe_copy(src, dst, script_dir)

    tools_to_copy = [
        ('tools/notification/matrix_notifier.py', 'matrix_notifier.py'),
        ('tools/notification/agent_intercom.py', 'agent_intercom.py'),
        ('tools/awake/awake_task_manager.py', 'awake_task_manager.py'),
        ('tools/avatar/octo_generator.py', 'octo_generator.py'),
        ('tools/avatar/octo_generator_feed.py', 'octo_generator_feed.py'),
        ('tools/avatar/octo_generator_play.py', 'octo_generator_play.py'),
        ('tools/avatar/octo_item_engine.py', 'octo_item_engine.py'),
        ('tools/avatar/octo_avatar_params.py', 'octo_avatar_params.py'),
        ('tools/avatar/avatar_catalog.json', 'avatar_catalog.json')
    ]
    for src_rel, dst_name in tools_to_copy:
        src = os.path.join(script_dir, src_rel)
        dst = os.path.join(home, 'toolbox', dst_name)
        if os.path.exists(src):
            safe_copy(src, dst, script_dir)

    # 餵食/玩耍物件標準模組(每物件一個),供 octo_generator_feed.py / octo_generator_play.py 載入
    items_src = os.path.join(script_dir, 'tools', 'avatar', 'octo_items')
    if os.path.isdir(items_src):
        items_dst = os.path.join(home, 'toolbox', 'octo_items')
        os.makedirs(items_dst, exist_ok=True)
        subprocess.run(['chmod', '755', items_dst], check=False)
        for item_file in sorted(os.listdir(items_src)):
            if item_file.endswith('.py'):
                safe_copy(os.path.join(items_src, item_file), os.path.join(items_dst, item_file), script_dir)

    rule_files_to_copy = ['agent_home_rules.md', 'AGENT_PROTOCOL.md', 'agent_rule_gen_template.txt']
    for rule_file in rule_files_to_copy:
        src_file = os.path.join(script_dir, rule_file)
        dst_file = os.path.join(home, rule_file)
        if os.path.exists(src_file):
            safe_copy(src_file, dst_file, script_dir)

    # 預先建立核心規範文件，確保由系統帳戶持有並設定 666 權限
    engine = agent_config.get('engine', 'gemini')
    engine_doc_name = 'CLAUDE.md'
    if engine == 'gemini' or engine == 'agy':
        engine_doc_name = 'GEMINI.md'
    elif engine == 'codex' or engine == 'pi':
        engine_doc_name = 'AGENTS.md'
        
    touch_path = os.path.join(home, engine_doc_name)
    if not os.path.exists(touch_path):
        try:
            with open(touch_path, 'a'): pass
        except Exception: pass
    if os.path.exists(touch_path):
        subprocess.run(['chmod', '666', touch_path], check=False)

    # 預先建立 avatar.md，比照上面 engine_doc_name 的做法設為系統帳戶持有、666
    # 權限。avatar/ 目錄本身是 755 (見 e3fb3dd「絕對 avatar 鎖定機制」，只讓系統
    # 帳戶能在此目錄下新建/覆寫 avatar 圖檔資產，防止 Agent 自己的 OS 帳戶繞過
    # Router API 直接竄改圖檔)，但這連帶讓 Agent 完全無法在該目錄「新建」任何
    # 檔案，包含純文字的 avatar.md 動機自述筆記。預先在此建立空檔並開 666，讓
    # Agent 之後只需要「覆寫既有檔案內容」而非「在目錄下新建檔案」，藉此繞過
    # 目錄權限限制，同時完全不影響 avatar 圖檔本身的鎖定機制
    # (2026-08-31 修復 Kenzan 回報的新 Agent 無法寫入 avatar.md 問題)。
    avatar_md_path = os.path.join(home, 'avatar', 'avatar.md')
    if not os.path.exists(avatar_md_path):
        try:
            with open(avatar_md_path, 'a'): pass
        except Exception: pass
    if os.path.exists(avatar_md_path):
        subprocess.run(['chmod', '666', avatar_md_path], check=False)

    knowledge_files = [
        ('tools/avatar/AGENT_AVATAR_GUIDE.md', 'AGENT_AVATAR_GUIDE.md'),
        ('tools/awake/AWAKE_FUNCTIONALITY.md', 'AWAKE_FUNCTIONALITY.md')
    ]
    for src_rel, dst_name in knowledge_files:
        src = os.path.join(script_dir, src_rel)
        dst = os.path.join(home, 'knowledge', dst_name)
        if os.path.exists(src):
            safe_copy(src, dst, script_dir)


    parent = script_dir
    while parent and parent != '/':
        subprocess.run(['chmod', '755', parent], check=False, stderr=subprocess.DEVNULL)
        parent = os.path.dirname(parent)
        
    subprocess.run(['chmod', '755', script_dir], check=False)
    subprocess.run(['chmod', '755', os.path.join(script_dir, 'agent_home')], check=False)

    return home

def setup_collaboration_links(agents, groups):
    """全域建立協作軟連結，不分群組，一律互相建立 _shared_space"""
    agent_names = [a['name'] for a in agents]
    
    expected_links = {name: set() for name in agent_names}
    
    print("🔗 處理全域協作連結 (Full Mesh)")
    for me in agent_names:
        my_home = os.path.join(AGENT_HOME_BASE, me)
        for partner in agent_names:
            if me == partner:
                continue
            
            target_real_path = os.path.join(AGENT_HOME_BASE, partner, 'my_shared_space')
            link_name = f"{partner}_shared_space"
            full_link_path = os.path.join(my_home, link_name)
            
            expected_links[me].add(link_name)
            rel_target = os.path.relpath(target_real_path, my_home)
            
            if os.path.lexists(full_link_path):
                try:
                    if os.path.isdir(full_link_path) and not os.path.islink(full_link_path):
                        import shutil
                        shutil.rmtree(full_link_path)
                    else:
                        os.unlink(full_link_path)
                except Exception:
                    pass
                
            try:
                os.symlink(rel_target, full_link_path)
                # print(f"   + 建立連結: {me} -> {partner}")
            except OSError as e:
                print(f"   ⚠️ 建立連結失敗: {e}")

    # 2. 清理過期或不屬於現在配置檔中的連結
    print("🧹 檢查並清理過期協作連結...")
    for agent in agent_names:
        home = os.path.join(AGENT_HOME_BASE, agent)
        if not os.path.exists(home):
            continue
            
        for item in os.listdir(home):
            if item.endswith("_shared_space"):
                full_path = os.path.join(home, item)
                if os.path.islink(full_path):
                    if item not in expected_links[agent]:
                        try:
                            os.unlink(full_path)
                            print(f"   - 移除過期連結: {agent}/{item}")
                        except OSError as e:
                            print(f"   ⚠️ 移除失敗: {e}")

def check_permissions():
    """寫入權限自檢"""
    home_dir = os.path.expanduser('~')
    test_file = os.path.join(home_dir, '.gemini', 'tmp', 'test_write.tmp')
    try:
        os.makedirs(os.path.dirname(test_file), exist_ok=True)
        with open(test_file, 'w') as f:
            f.write('test')
        os.remove(test_file)
    except PermissionError:
        print(f"❌ 錯誤: 權限不足，無法寫入 {home_dir}。請確認目錄權限。")
        sys.exit(1)
    except Exception as e:
        pass # 其他錯誤略過，不中斷主流程


def tmux_cmd(tmux_args):
    """Helper function to run tmux commands"""
    return tmux_args


def wait_for_prompt(session_name, window_name, engine, max_wait=30):
    start_time = time.time()
    if engine == 'claude':
        prompt_markers = ['Claude', 'bypass permissions on']
    elif engine == 'codex':
        prompt_markers = ['OpenAI', '› ']
    elif engine == 'agy':
        prompt_markers = ['Antigravity CLI', '>']
    elif engine == 'pi':
        prompt_markers = ['Pi']
    else:  # gemini
        prompt_markers = ['Gemini', 'YOLO']

    consecutive_detections = 0
    required_detections = 3
    trust_handled = False

    while time.time() - start_time < max_wait:
        try:
            result = subprocess.run(
                ['tmux'] + tmux_cmd(['capture-pane', '-t', f'{session_name}:{window_name}', '-p']),
                capture_output=True, text=True
            )
            output = result.stdout
            if not output:
                consecutive_detections = 0
                time.sleep(0.5)
                continue

            detected = False
            if all(marker in output for marker in prompt_markers):
                detected = True

            if engine != 'pi' and not trust_handled and ('Trust folder' in output or 'trust the contents' in output.lower() or 'trust' in output.lower()):
                print(f"       🛡️  偵測到 {engine.capitalize()} 信任目錄提示，正在自動授權…")
                subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{window_name}', 'Enter']))
                trust_handled = True
                time.sleep(2)
                continue

            if detected:
                consecutive_detections += 1
                if consecutive_detections >= required_detections:
                    print(f"       ✅ {engine} CLI 完全就緒 (穩定偵測提示 {consecutive_detections} 次)")
                    return True
            else:
                consecutive_detections = 0
        except Exception:
            consecutive_detections = 0
        time.sleep(0.5)

    return False

def _venv_bootstrap_script(is_docker):
    """回傳 .init_venv.sh 開頭「建立或修復 .venv」的 bash 片段。
    原生模式維持原樣：沒有 .venv 才用 python3 建。
    Docker 模式：(1) 以 --system-site-packages 建立，讓容器系統裝好的套件(requests、flask 等)在 .venv 內可見；
    (2) 既有 .venv 若直譯器版本和容器的 Python 不同(換 Python 版本後舊 .venv 會對不上、甚至壞掉)就整個重建；
    (3) 既有同版本 .venv 若沒開 system-site-packages，補開(舊版建的 .venv 也能自癒)。"""
    if not is_docker:
        return (
            'if [ ! -d ".venv" ]; then\n'
            '    python3 -m venv .venv\n'
            'fi\n'
        )
    return (
        'SYS_PYTHON=/usr/local/bin/python3; [ -x "$SYS_PYTHON" ] || SYS_PYTHON=python3\n'
        'if [ -d ".venv" ]; then\n'
        '    VENV_V="$(.venv/bin/python3 -c \'import sys; print("%d.%d" % sys.version_info[:2])\' 2>/dev/null)"\n'
        '    SYS_V="$($SYS_PYTHON -c \'import sys; print("%d.%d" % sys.version_info[:2])\')"\n'
        '    if [ "$VENV_V" != "$SYS_V" ]; then rm -rf .venv; fi\n'
        'fi\n'
        'if [ ! -d ".venv" ]; then\n'
        '    $SYS_PYTHON -m venv --system-site-packages .venv\n'
        'fi\n'
        'sed -i \'s/^include-system-site-packages = false/include-system-site-packages = true/\' .venv/pyvenv.cfg 2>/dev/null || true\n'
    )

AVATAR_TASK_MARKER = "=== 視覺形象建構任務 ==="


def avatar_seed_block(agent_config, script_dir, home_path):
    """訂閱初始化時用戶指定的形象參數(config 裡該奧可托的 avatar_params):驗證通過、且這隻奧可托還沒有頭像,就回傳要放進
    規範生成提示的『依參數生成』段落;否則回傳空字串(維持由奧可托自選形象)。驗證用共用白名單模組,不通過就只印警告,不讓啟動失敗。"""
    raw = agent_config.get('avatar_params')
    if not raw:
        return ''
    if any(os.path.exists(os.path.join(home_path, 'avatar', f)) for f in ('base.webm', 'base.png')):
        return ''      # 已有頭像(例如 /fix 重啟):不再用種子重生成
    try:
        avatar_dir = os.path.join(script_dir, 'tools', 'avatar')
        if avatar_dir not in sys.path:
            sys.path.insert(0, avatar_dir)
        import octo_avatar_params as P
        params, errors = P.validate(raw)
    except Exception as e:
        print(f"   ⚠️ {agent_config.get('name')} 的 avatar_params 無法驗證({e}),改由奧可托自選形象")
        return ''
    if errors:
        print(f"   ⚠️ {agent_config.get('name')} 的 avatar_params 驗證失敗,改由奧可托自選形象: {'; '.join(errors)}")
        return ''
    return (
        "完成客製化的自我認知撰寫後,請生成你的 avatar。你的形象參數已由用戶指定,不是由你決定:\n"
        f"{P.dumps(params)}\n"
        "請原樣執行下列指令(不得增減或改動任何參數,也不要更改你自己的名字);Avatar 初次建立不需要 token:\n"
        f"{P.generator_command(params)}\n"
        "指令輸出「表情更新成功」後,再依 ./knowledge/AGENT_AVATAR_GUIDE.md 的「最終成果展示」向使用者展示成果。"
    )


def with_avatar_seed(gen_template, seed_block):
    """把規範生成提示的「視覺形象建構任務」段換成依參數生成;沒有種子段落或模板裡找不到標記就原樣回傳。"""
    if seed_block and AVATAR_TASK_MARKER in gen_template:
        return gen_template.split(AVATAR_TASK_MARKER, 1)[0] + AVATAR_TASK_MARKER + "\n" + seed_block + "\n"
    return gen_template


def spawn_agent(agent_config, script_dir, session_name, is_first=False):
    sys.path.append(script_dir)
    from config import COLLABORATION_GROUPS, SYS_PREFIX, AGENT_PASSWORD

    name = agent_config['name']
    engine = agent_config['engine']
    usecase = agent_config.get('usecase', 'No description')
    home_path = os.path.join(script_dir, 'agent_home', name)
    is_docker = os.path.exists('/.dockerenv')

    rules_path = os.path.join(script_dir, 'agent_home_rules.md')
    template_path = os.path.join(script_dir, 'agent_rule_gen_template.txt')
    with open(template_path, 'r') as f:
        gen_template = f.read()
    gen_template = with_avatar_seed(gen_template, avatar_seed_block(agent_config, script_dir, home_path))

    collab_context_lines = []
    for grp in COLLABORATION_GROUPS:
        if name in grp.get('members', []):
            collab_context_lines.append(f"- Belonging to team: {grp.get('name')} ({grp.get('description', '')})")
            collab_context_lines.append("  Team member responsibilities:")
            roles = grp.get('roles', {})
            for member, role in roles.items():
                marker = " (you)" if member == name else ""
                collab_context_lines.append(f"  * {member}{marker}: {role}")
            collab_context_lines.append("")

    collab_context = "\n".join(collab_context_lines) if collab_context_lines else "No specific collaboration team configuration."

    print(f"   ▸ 啟動 Agent: {name} ({engine})")
    
    if is_first:
        subprocess.run(['tmux'] + tmux_cmd(['rename-window', '-t', f'{session_name}:0', name]), check=True)
    else:
        # 清除既有同名視窗，避免 duplicate window 導致 send-keys 目標無法解析而觸發卡死(Crash)
        try:
            result = subprocess.run(['tmux', 'list-windows', '-t', session_name, '-F', '#W:#I'], capture_output=True, text=True)
            for line in result.stdout.splitlines():
                if line.startswith(f"{name}:"):
                    win_id = line.split(':')[1]
                    subprocess.run(['tmux', 'kill-window', '-t', f'{session_name}:{win_id}'])
        except Exception:
            pass
        subprocess.run(['tmux'] + tmux_cmd(['new-window', '-t', session_name, '-n', name]), check=True)

    cyber_path = os.path.join(home_path, 'octo_cyberbrain')
    shell_path = os.path.join(cyber_path, 'shell')

    env_file = os.path.join(cyber_path, '.cyberbrain_env')
    with open(env_file, 'w') as ef:
        ef.write(f"AGENT_NAME={name}\nTMUX_SESSION_NAME={session_name}\nROUTER_PORT={os.environ.get('ROUTER_PORT', '12210')}\n")
    subprocess.run(['chmod', '644', env_file], check=False)


    pipe_manager = os.path.join(script_dir, 'tools', 'cyberbrain', 'cyberbrain_pipe_manager.py')
    shell_log_path = os.path.join(shell_path, 'octo_shell.log')
    ghost_json_path = os.path.join(cyber_path, 'ghost', 'octo_ghost.json')
    responder_script = os.path.join(script_dir, 'auto_permission_responder.py')

    pipe_cmd = f"bash -c 'tee >(python3 -u {responder_script} {session_name}:{name}) | python3 -u {pipe_manager} {shell_log_path} {session_name}:{name}'"
    if engine == 'pi':
        # Pi 的 --approve 不會跳出互動式權限提示，不需要 auto_permission_responder 這層自動核准分流
        pipe_cmd = f"python3 -u {pipe_manager} {shell_log_path} {session_name}:{name}"
    subprocess.run(['tmux'] + tmux_cmd(['pipe-pane', '-o', '-t', f'{session_name}:{name}', pipe_cmd]), check=True)

    # 預先建立 octo_shell.log 與 octo_ghost.json，確保其 Inode 被鎖定為 666 權限，
    # 避免之後由 agent 帳戶首次建立而變成 agent 擁有的 644，導致其他帳戶(重置腳本)寫入 EACCES
    for pre_path, pre_content in ((shell_log_path, ""), (ghost_json_path, '{"keywords": [], "file_paths": [], "semantic_outline": []}')):
        if not os.path.exists(pre_path):
            try:
                with open(pre_path, 'w', encoding='utf-8') as f:
                    f.write(pre_content)
            except: pass
        if os.path.exists(pre_path):
            subprocess.run(['chmod', '666', pre_path], check=False)

    # 預先建立 task_memo.txt，確保其 Inode 被鎖定為 666 權限，避免權限衝突
    task_memo_path = os.path.join(cyber_path, 'task_memo.txt')
    if not os.path.exists(task_memo_path):
        try:
            with open(task_memo_path, 'w', encoding='utf-8') as f:
                f.write("")
        except: pass
    if os.path.exists(task_memo_path):
        subprocess.run(['chmod', '666', task_memo_path], check=False)

    # === 新增：Overlay Virtual Environment 初始化腳本 ===
    main_venv_path = os.path.join(script_dir, '.venv')
    main_python = os.path.join(main_venv_path, 'bin', 'python3')
    main_sp_path = ""
    if os.path.exists(main_python):
        try:
            main_sp_result = subprocess.run([main_python, '-c', "import sysconfig; print(sysconfig.get_paths()['purelib'])"], capture_output=True, text=True)
            main_sp_path = main_sp_result.stdout.strip()
        except: pass

    init_venv_script = os.path.join(home_path, '.init_venv.sh')
    with open(init_venv_script, 'w') as f:
        f.write(f"#!/bin/bash\n")
        f.write(_venv_bootstrap_script(is_docker))
        f.write(f"if [ -n \"{main_sp_path}\" ] && [ -d \".venv\" ]; then\n")
        f.write(f"    .venv/bin/python3 -c \"import sysconfig, os; p=sysconfig.get_paths()['purelib'] + '/octo_core_overlay.pth'; [os.chmod(p, 0o666) if os.path.exists(p) else None]; open(p, 'w').write('{main_sp_path}\\\\n'); os.chmod(p, 0o444)\"\n")
        f.write(f"    python3 -c \"import os, site; user_site = site.USER_SITE; os.makedirs(user_site, exist_ok=True); p = os.path.join(user_site, 'octo_shared_venv.pth'); [os.chmod(p, 0o666) if os.path.exists(p) else None]; open(p, 'w').write('{main_sp_path}\\\\n'); os.chmod(p, 0o444)\"\n")
        f.write(f"fi\n")
    subprocess.run(['chmod', '777', init_venv_script], check=False)
    # ====================================================

    model = agent_config.get('model', '').strip()

    if engine == 'gemini':
        cmd = 'gemini --yolo'
        if model and model.lower() != 'auto': cmd += f' --model {model}'
        engine_doc_name = 'GEMINI.md'
    elif engine == 'codex':
        cmd = 'codex --yolo'
        if model and model.lower() != 'auto': cmd += f' --model {model}'
        engine_doc_name = 'AGENTS.md'
    elif engine == 'agy':
        cmd = 'agy --dangerously-skip-permissions'
        if model: cmd += f' --model "{model}"'
        engine_doc_name = 'GEMINI.md'
    elif engine == 'pi':
        cmd = 'pi --approve'
        if model: cmd += f' --model {model}'
        engine_doc_name = 'AGENTS.md'
    else:
        cmd = 'claude --permission-mode bypassPermissions'
        if model and model.lower() != 'auto': cmd += f' --model {model}'
        engine_doc_name = 'CLAUDE.md'

    agent_user = f"agent_{name.lower()}"


    if is_docker:
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', f'cd {home_path}']), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(1)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'clear', 'Enter']), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['clear-history', '-t', f'{session_name}:{name}']), check=True)
        venv_activate = os.path.join(home_path, '.venv', 'bin', 'activate')
        chained_cmd = f"./.init_venv.sh && [ -f \"{venv_activate}\" ] && source \"{venv_activate}\""
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', chained_cmd, 'Enter']), check=True)
        time.sleep(4)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', cmd]), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
    else:
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', f'su - {agent_user}']), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(2) 
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', AGENT_PASSWORD]), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(2) 
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', f'cd {home_path}']), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(1) 
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'clear', 'Enter']), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['clear-history', '-t', f'{session_name}:{name}']), check=True)
        venv_activate = os.path.join(home_path, '.venv', 'bin', 'activate')
        chained_cmd = f"./.init_venv.sh && [ -f \"{venv_activate}\" ] && source \"{venv_activate}\""
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', chained_cmd, 'Enter']), check=True)
        time.sleep(4)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', cmd]), check=True)
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)

    print(f"     ⏳ 等待 {name} CLI 啟動…")
    if not wait_for_prompt(session_name, name, engine, max_wait=60):
        print(f"     ❌ {name} 啟動失敗 (在 60 秒內未偵測到 {engine} 提示)")
        # 啟動失敗也要解除旗標:否則 .fix_flag/.rotation_flag 永久殘留,該 agent 之後的用戶訊息全被暫存閘吞掉
        for f_name in ['.rotation_flag', '.fix_flag']:
            f_path = os.path.join(AGENT_HOME_BASE, name, 'octo_cyberbrain', f_name)
            if os.path.exists(f_path):
                try: os.remove(f_path)
                except: pass
        return False

    time.sleep(3)

    doc_path = os.path.join(home_path, engine_doc_name)
    if os.path.exists(doc_path) and os.path.getsize(doc_path) > 0:
        print(f"     ✅ {engine_doc_name} 已存在且非空，跳過初始注入 (保護現有規格)")
        print(f"     🔄 執行對話復原流程…")
        
        # 無條件發送 ESC 以中斷任何執行中的背景程序 (例如 Codex MCP) 或殘留的 Auto-complete 選單
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Escape']), check=True)
        time.sleep(1)

        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[200~']))
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '-l', '--', '/resume']), check=True)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[201~']))
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        
        # 統一防呆清除機制 (確保 /resume 後無條件解除鎖定)
        agent_dir = os.path.join(AGENT_HOME_BASE, name)
        for f_name in ['.rotation_flag', '.fix_flag']:
            f_path = os.path.join(agent_dir, 'octo_cyberbrain', f_name)
            if os.path.exists(f_path):
                try: os.remove(f_path)
                except: pass
                
        time.sleep(3)

        if engine == 'gemini':
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Down']), check=True)
            time.sleep(1)

        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(1)
        if engine == 'pi':
            # /resume 開出 session 清單後，上面的 Enter 已選取並載入紀錄，最後送 Esc 收尾
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Escape']), check=True)
        else:
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'q']), check=True)
            time.sleep(0.5)
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'BSpace']), check=True)
        time.sleep(0.5)

        print(f"     ⏳ 等待提示符復原…")
        wait_for_prompt(session_name, name, engine, max_wait=10)
        time.sleep(1)
    else:
        print(f"     ✨ 觸發 {name} 規格檔案的自我建構…")
        rules_path = os.path.join(home_path, 'agent_home_rules.md')
        protocol_path = os.path.join(home_path, 'AGENT_PROTOCOL.md')

        prompt = f"{SYS_PREFIX}\n" + (gen_template.replace('{agent_name}', name)
                                .replace('{agent_usecase}', usecase)
                                .replace('{engine_doc_name}', engine_doc_name)
                                .replace('{rules_path}', rules_path)
                                .replace('{protocol_path}', protocol_path)
                                .replace('{collaboration_context}', collab_context)
                                .replace('{home_path}', home_path))

        prompt_file = os.path.join(script_dir, f".prompt_temp_{name}")
        with open(prompt_file, 'w') as f: f.write(prompt)
        with open(prompt_file, 'r') as pf: prompt_content = pf.read()

        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[200~']))
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '-l', '--', prompt_content]), check=True)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[201~']))
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        time.sleep(0.2)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        os.remove(prompt_file)


    return True


def main():
    parser = argparse.ArgumentParser(description="OctoMatrix Agent Setup and Spawner")
    parser.add_argument('--agent', type=str, help='Specific agent to spawn (for /fix)')
    parser.add_argument('--all', action='store_true', help='Spawn all agents from config')
    args = parser.parse_args()

    print("🧬  正在初始化 Agent 生態環境...")
    check_permissions()
    
    script_dir = os.environ.get('SCRIPT_DIR', BASE_DIR)
    session_name = os.environ.get('TMUX_SESSION_NAME', load_config().get('tmux', {}).get('session_name', 'ai_octomatrix'))
    
    config = load_config()
    agents = config.get('agents', [])
    groups = config.get('collaboration_groups', [])
    
    # 防呆：確保 Tmux Session 存在，否則自動建立
    result = subprocess.run(['tmux', 'has-session', '-t', session_name], capture_output=True)
    if result.returncode != 0:
        print(f"   [Auto-Fix] Tmux session '{session_name}' not found. Creating it automatically...")
        subprocess.run(['tmux', 'new-session', '-d', '-s', session_name], check=True)
    
    # Determine which agents to process
    target_agents = []
    if args.agent:
        target_agents = [a for a in agents if a['name'] == args.agent]
        if not target_agents:
            print(f"❌ 找不到 Agent {args.agent} 於配置檔")
            sys.exit(1)
    elif args.all:
        target_agents = agents
    else:
        print("❌ Please specify --agent <name> or --all")
        sys.exit(1)

    # 1. 建立目錄 (只針對目標 agent，但 collaboration links 還是全局更新比較好，這裡保持全部更新或只更新部分)
    for agent in target_agents:
        setup_agent_dirs(agent, script_dir)

    # 3. 建立協作連結 (全局)
    setup_collaboration_links(agents, groups)
    
    
    
    # 5. 清理注入殘留鎖
    for agent in target_agents:
        agent_dir = os.path.join(AGENT_HOME_BASE, agent['name'])
        pending_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_user.txt')
        if os.path.exists(pending_file):
            try: os.remove(pending_file)
            except: pass

    list_path = os.path.join(script_dir, 'agent_home', '.system_distributed_files.txt')
    if args.all and os.path.exists(list_path):
        os.remove(list_path)

    # 6. 啟動 Tmux 與注入
    if args.agent:
        spawn_agent(target_agents[0], script_dir, session_name, is_first=False)
        try:
            from config import SYS_PREFIX, MATRIX_USERNAME
            test_msg = f"{SYS_PREFIX}執行 python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm 發符合當下心情的貼圖，接著執行 python3 toolbox/matrix_notifier.py '{{向 {MATRIX_USERNAME} 問候，並說明你剛從修復程序中重啟}}'"
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{args.agent}', test_msg], check=True)
            time.sleep(0.5)
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{args.agent}', 'Enter'], check=True)
            print(f"   ✓ 已發送測試訊息至: {args.agent}")
        except Exception as e:
            print(f"   ⚠️ 發送測試訊息失敗: {e}")
    elif args.all:
        for i, agent_config in enumerate(target_agents):
            spawn_agent(agent_config, script_dir, session_name, is_first=(i==0))

    print("✅ 環境初始化與啟動完成")

if __name__ == '__main__':
    main()
