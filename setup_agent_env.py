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
# Responsible for initializing Agent home directory structure and collaboration links

import os
import sys
import argparse
import time
import yaml
import shutil
import subprocess

# Define paths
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
        # Record paths of system-distributed files
        list_path = os.path.join(script_dir, 'agent_home', '.system_distributed_files.txt')
        with open(list_path, 'a') as list_file:
            list_file.write(dst + '\n')

def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(f"❌ Error: Configuration file not found {CONFIG_PATH}")
        sys.exit(1)
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

def setup_agent_dirs(agent_config, script_dir):
    """Establish single Agent directory structure and copy static scripts"""
    agent_name = agent_config['name']
    home = os.path.join(AGENT_HOME_BASE, agent_name)
    
    # Define all subdirectories to create and assign initial permissions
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
    
    # Create main directory and assign permissions
    os.makedirs(home, exist_ok=True)
    subprocess.run(['chmod', '1777', home], check=False)
    
    # Loop through all subdirectories for creation and permission assignment
    for d in subdirs:
        path = os.path.join(home, d)
        os.makedirs(path, exist_ok=True)
        if d in ['avatar', 'avatar/emojis', 'avatar/food', 'avatar/toy', 'avatar_state']:
            subprocess.run(['chmod', '755', path], check=False)
        elif d == 'downloads_temp':
            # No sticky bit: files downloaded by the telegram/discord/slack
            # gateways are owned by whichever system user runs that service, and
            # the Agent needs to be able to delete/move files it receives. A
            # sticky bit would block that at the kernel level (only the file
            # owner, directory owner, or root may delete another user's file in
            # a sticky directory).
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

    # Standard feed/play item modules (one per item), loaded by octo_generator_feed.py / octo_generator_play.py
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

    # Pre-create core specification documents, ensure they are owned by the system account and set to 666 permissions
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

    # Pre-create avatar.md, following the same pattern as engine_doc_name above:
    # owned by the system account, mode 666. The avatar/ directory itself is 755
    # (see e3fb3dd, "absolute avatar locking mechanism" — only the system account
    # may create/overwrite avatar image assets there, so the agent's own OS
    # account can't bypass the Router API and tamper with images directly), but
    # that also makes it impossible for the agent to "create" any file in that
    # directory at all, including the plain-text avatar.md motivation notes.
    # Pre-creating an empty file here means the agent only ever needs to
    # "overwrite an existing file's contents" rather than "create a new file in
    # the directory," sidestepping the directory permission while leaving the
    # avatar image locking mechanism itself untouched (2026-08-31 fix for the
    # bug Kenzan reported: new agents can't write avatar.md).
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
    """Globally create collaboration symlinks, regardless of groups, establishing _shared_space for everyone"""
    agent_names = [a['name'] for a in agents]
    
    expected_links = {name: set() for name in agent_names}
    
    print("🔗 Processing global collaboration links (Full Mesh)")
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
                # print(f"   + Created link: {me} -> {partner}")
            except OSError as e:
                print(f"   ⚠️ Failed to create link: {e}")

    # 2. Clean up expired or non-configured links
    print("🧹 Checking and cleaning up expired collaboration links...")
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
                            print(f"   - Removed expired link: {agent}/{item}")
                        except OSError as e:
                            print(f"   ⚠️ Failed to remove link: {e}")

def check_permissions():
    """Write permission self-check"""
    home_dir = os.path.expanduser('~')
    test_file = os.path.join(home_dir, '.gemini', 'tmp', 'test_write.tmp')
    try:
        os.makedirs(os.path.dirname(test_file), exist_ok=True)
        with open(test_file, 'w') as f:
            f.write('test')
        os.remove(test_file)
    except PermissionError:
        print(f"❌ Error: Insufficient permissions, cannot write to {home_dir}. Please check directory permissions.")
        sys.exit(1)
    except Exception as e:
        pass # Ignore other errors, do not interrupt main flow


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
                print(f"       🛡️  Detected {engine.capitalize()} trust prompt, auto-authorizing…")
                subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{window_name}', 'Enter']))
                trust_handled = True
                time.sleep(2)
                continue

            if detected:
                consecutive_detections += 1
                if consecutive_detections >= required_detections:
                    print(f"       ✅ {engine} CLI fully ready (prompt stably detected {consecutive_detections} times)")
                    return True
            else:
                consecutive_detections = 0
        except Exception:
            consecutive_detections = 0
        time.sleep(0.5)

    return False

def _venv_bootstrap_script(is_docker):
    """Return the bash snippet at the top of .init_venv.sh that creates or repairs .venv.
    Native mode is unchanged: create it with python3 only if missing.
    Docker mode: (1) create it with --system-site-packages so packages installed in the container system
    (requests, flask, ...) are visible inside .venv; (2) if an existing .venv was built by a different Python
    version than the container's (it breaks after a Python bump), rebuild it; (3) if a same-version .venv does not
    have system-site-packages enabled, switch it on (venvs created by older versions heal themselves)."""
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

AVATAR_TASK_MARKER = "=== Visual Identity Construction Task ==="


def avatar_seed_block(agent_config, script_dir, home_path):
    """Look parameters the user picked at subscription time (avatar_params on the octopus in config): if they validate and the octopus has no avatar yet,
    return the "generate from these parameters" paragraph for the spec-generation prompt; otherwise return '' (the octopus designs its own look).
    Validation uses the shared whitelist module; a failure only prints a warning and never stops the start."""
    raw = agent_config.get('avatar_params')
    if not raw:
        return ''
    if any(os.path.exists(os.path.join(home_path, 'avatar', f)) for f in ('base.webm', 'base.png')):
        return ''      # already has an avatar (e.g. a /fix restart): do not regenerate from the seed
    try:
        avatar_dir = os.path.join(script_dir, 'tools', 'avatar')
        if avatar_dir not in sys.path:
            sys.path.insert(0, avatar_dir)
        import octo_avatar_params as P
        params, errors = P.validate(raw)
    except Exception as e:
        print(f"   ⚠️ avatar_params of {agent_config.get('name')} could not be validated ({e}); the octopus will design its own look")
        return ''
    if errors:
        print(f"   ⚠️ avatar_params of {agent_config.get('name')} failed validation; the octopus will design its own look: {'; '.join(errors)}")
        return ''
    return (
        "After completing the customized self-awareness writing, generate your avatar. Your look parameters were chosen by the user, not by you:\n"
        f"{P.dumps(params)}\n"
        "Run the following command exactly as written (do not add, remove or change any parameter, and do not change your own name); creating your avatar for the first time does not require a token:\n"
        f"{P.generator_command(params)}\n"
        'After the command prints the success message, present the result to the user as described in "Final Showcase" in ./knowledge/AGENT_AVATAR_GUIDE.md.'
    )


def with_avatar_seed(gen_template, seed_block):
    """Replace the "Visual Identity Construction Task" section of the spec-generation prompt with the generate-from-parameters paragraph; return the template unchanged if there is no seed or no marker."""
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

    print(f"   ▸ Starting Agent: {name} ({engine})")
    
    if is_first:
        subprocess.run(['tmux'] + tmux_cmd(['rename-window', '-t', f'{session_name}:0', name]), check=True)
    else:
        # Clear existing window with the same name to prevent send-keys target resolution failure (Crash)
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
        # Pi's --approve doesn't surface interactive permission prompts, so no auto_permission_responder stage is needed
        pipe_cmd = f"python3 -u {pipe_manager} {shell_log_path} {session_name}:{name}"
    subprocess.run(['tmux'] + tmux_cmd(['pipe-pane', '-o', '-t', f'{session_name}:{name}', pipe_cmd]), check=True)

    # Pre-create octo_shell.log and octo_ghost.json so their inodes are locked with 666 permissions,
    # avoiding agent-owned 644 files created on first write, which cause EACCES for other accounts (rotate script)
    for pre_path, pre_content in ((shell_log_path, ""), (ghost_json_path, '{"keywords": [], "file_paths": [], "semantic_outline": []}')):
        if not os.path.exists(pre_path):
            try:
                with open(pre_path, 'w', encoding='utf-8') as f:
                    f.write(pre_content)
            except: pass
        if os.path.exists(pre_path):
            subprocess.run(['chmod', '666', pre_path], check=False)

    # Pre-initialize task_memo.txt to ensure Inode and owner are locked with 666 permissions
    task_memo_path = os.path.join(cyber_path, 'task_memo.txt')
    if not os.path.exists(task_memo_path):
        try:
            with open(task_memo_path, 'w', encoding='utf-8') as f:
                f.write("")
        except: pass
    if os.path.exists(task_memo_path):
        subprocess.run(['chmod', '666', task_memo_path], check=False)

    # === ADD: Overlay Virtual Environment Initialization Script ===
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

    print(f"     ⏳ Waiting for {name} CLI to start…")
    if not wait_for_prompt(session_name, name, engine, max_wait=60):
        print(f"     ❌ {name} startup failed (no {engine} prompt detected within 60 seconds)")
        # Release the flags on a failed start too: otherwise .fix_flag/.rotation_flag stay forever and every later user message of this agent is swallowed by the pending gate
        for f_name in ['.rotation_flag', '.fix_flag']:
            f_path = os.path.join(AGENT_HOME_BASE, name, 'octo_cyberbrain', f_name)
            if os.path.exists(f_path):
                try: os.remove(f_path)
                except: pass
        return False

    time.sleep(3)

    doc_path = os.path.join(home_path, engine_doc_name)
    if os.path.exists(doc_path) and os.path.getsize(doc_path) > 0:
        print(f"     ✅ {engine_doc_name} already exists and is not empty, skip initialization injection (protect existing specification)")
        print(f"     🔄 Executing conversation recovery process…")
        
        # Unconditionally send ESC to interrupt any running background task (e.g. Codex MCP) or residual Auto-complete menus
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Escape']), check=True)
        time.sleep(1)

        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[200~']))
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '-l', '--', '/resume']), check=True)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', '\x1b[201~']))
        time.sleep(0.5)
        subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Enter']), check=True)
        
        # Unified Fail-Safe Clearance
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
            # After /resume opens the session list, the Enter above selects and loads the session; finish with Escape
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'Escape']), check=True)
        else:
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'q']), check=True)
            time.sleep(0.5)
            subprocess.run(['tmux'] + tmux_cmd(['send-keys', '-t', f'{session_name}:{name}', 'BSpace']), check=True)
        time.sleep(0.5)

        print(f"     ⏳ Waiting for prompt recovery…")
        wait_for_prompt(session_name, name, engine, max_wait=10)
        time.sleep(1)
    else:
        print(f"     ✨ Triggering {name} self-construction of specification file…")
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

    print("🧬  Initializing Agent Ecosystem...")
    check_permissions()
    
    script_dir = os.environ.get('SCRIPT_DIR', BASE_DIR)
    session_name = os.environ.get('TMUX_SESSION_NAME', load_config().get('tmux', {}).get('session_name', 'ai_octomatrix'))
    
    config = load_config()
    agents = config.get('agents', [])
    groups = config.get('collaboration_groups', [])
    
    # Fail-safe: Ensure Tmux Session exists, otherwise auto-create
    result = subprocess.run(['tmux', 'has-session', '-t', session_name], capture_output=True)
    if result.returncode != 0:
        print(f"   [Auto-Fix] Tmux session '{session_name}' not found. Creating it automatically...")
        subprocess.run(['tmux', 'new-session', '-d', '-s', session_name], check=True)
    
    # Determine which agents to process
    target_agents = []
    if args.agent:
        target_agents = [a for a in agents if a['name'] == args.agent]
        if not target_agents:
            print(f"❌ Cannot find Agent {args.agent} in config file")
            sys.exit(1)
    elif args.all:
        target_agents = agents
    else:
        print("❌ Please specify --agent <name> or --all")
        sys.exit(1)

    # 1. Create directories (only for target agent, but collaboration links update globally)
    for agent in target_agents:
        setup_agent_dirs(agent, script_dir)

    # 3. Create collaboration links (global)
    setup_collaboration_links(agents, groups)

    # 5. Clean up injection residual locks
    for agent in target_agents:
        agent_dir = os.path.join(AGENT_HOME_BASE, agent['name'])
        pending_file = os.path.join(agent_dir, 'octo_cyberbrain', 'pending_user.txt')
        if os.path.exists(pending_file):
            try: os.remove(pending_file)
            except: pass

    list_path = os.path.join(script_dir, 'agent_home', '.system_distributed_files.txt')
    if args.all and os.path.exists(list_path):
        os.remove(list_path)

    # 6. Start Tmux and inject
    if args.agent:
        spawn_agent(target_agents[0], script_dir, session_name, is_first=False)
        try:
            from config import SYS_PREFIX, MATRIX_USERNAME
            test_msg = f"{SYS_PREFIX}Run python3 toolbox/matrix_notifier.py --file sticker avatar/emojis/{{mood}}.webm to send a sticker matching your mood, then run python3 toolbox/matrix_notifier.py '{{Greet {MATRIX_USERNAME} and state you just restarted from a fix procedure}}'"
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{args.agent}', test_msg], check=True)
            time.sleep(0.5)
            subprocess.run(['tmux', 'send-keys', '-t', f'{session_name}:{args.agent}', 'Enter'], check=True)
            print(f"   ✓ Sent test message to: {args.agent}")
        except Exception as e:
            print(f"   ⚠️ Failed to send test message: {e}")
    elif args.all:
        for i, agent_config in enumerate(target_agents):
            spawn_agent(agent_config, script_dir, session_name, is_first=(i==0))

    print("✅ Environment initialization and startup complete")

if __name__ == '__main__':
    main()
