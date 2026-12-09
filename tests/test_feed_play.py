#!/usr/bin/env python3
"""餵食/玩耍(feed、play)與階段式頭像素材(續傳憑證、階段上傳、abort)的單元與整合測試。

用法:python3 tests/test_feed_play.py
測試在專案的暫存副本內執行(router 匯入時會寫 .router_port,不污染原目錄),
所有 Agent 目錄都在暫存目錄,不碰真實環境。
"""
import io, os, shutil, sys, tempfile, time, types, unittest, zipfile, importlib

SRC = os.environ.get('OCTO_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # OCTO_REPO 可指向 core 目錄,Http 類的測試同樣適用
TMP = tempfile.mkdtemp(prefix='octo_feedplay_')
WORK = os.path.join(TMP, 'repo')
shutil.copytree(SRC, WORK, ignore=shutil.ignore_patterns('.git', '__pycache__', 'node_modules', '*.log', 'tests'))
sys.path.insert(0, WORK)
os.chdir(WORK)
router = importlib.import_module('octo_router')
import feed, play  # noqa: E402

AGENTS_DIR = os.path.join(TMP, 'agent_home')
router.AGENT_HOME_BASE = AGENTS_DIR
router.AGENTS[:] = [{'name': 'Tester'}]
NAME = 'Tester'


class Inj:
    def __init__(self): self.calls = []
    def inject(self, content, agent_name, interrupt_first=False): self.calls.append(content); return True
    def check_session(self, name): return True


class Notif:
    def __init__(self): self.texts = []; self.files = []
    def notify(self, source, tmpl, ctx=None, **kw): self.texts.append((ctx or {}).get('content', '')); return True
    def notify_file(self, source, path, file_type='document', **kw): self.files.append((path, file_type)); return True


def fresh_agent():
    home = os.path.join(AGENTS_DIR, NAME)
    shutil.rmtree(home, ignore_errors=True)
    for d in ('avatar', 'avatar/emojis', 'avatar/food', 'avatar/toy', 'avatar_state', 'octo_cyberbrain'):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    router.avatar_stage_tickets.clear(); router.avatar_tokens.clear()
    return home


def make_msg(content, source='telegram'):
    return router.MCMessage(source=source, user_id='u', username='U', content=content, metadata={'target_agent': NAME})


def day_start():
    """今天本地 00:01 的時間戳:模擬的時間都落在同一天內,不會因為真實時間接近午夜而跨日(try_count 以日期做惰性歸零)。"""
    lt = time.localtime(); return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 1, 0, 0, 0, -1))


def count_at(mod, home, limit, cool, counts, ts):
    """以模擬時間 ts 呼叫 try_count,並把計次檔的 mtime 對齊 ts(try_count 以 mtime 判斷冷卻與歸零,真實 mtime 會是『現在』)。"""
    res = mod.try_count(home, limit, cool, counts, now_ts=ts)
    p = os.path.join(home, 'avatar_state', os.path.basename(mod.__file__).replace('.py', '') + '_count.txt')
    if os.path.exists(p): os.utime(p, (ts, ts))
    return res


class FeedCounting(unittest.TestCase):
    def test_item_parsing(self):
        self.assertEqual(feed.get_item('1')[0], feed.ITEMS[0][1])
        self.assertIsNone(feed.get_item('abc')); self.assertIsNone(feed.get_item('99')); self.assertIsNone(feed.get_item(''))

    def test_daily_limit_and_cooldown(self):
        home = fresh_agent(); t = day_start()
        res = [count_at(feed, home, 4, 3600, [2], t + i) for i in range(6)]
        self.assertEqual([r[0] for r in res], ['ok', 'ok', 'cooldown', 'cooldown', 'cooldown', 'cooldown'])   # 完成 2 次後冷卻,冷卻不計次
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 4000), ('ok', 3))
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 8000), ('ok', 4))
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 12000)[0], 'full')

    def test_lazy_reset_next_day(self):
        home = fresh_agent(); t = day_start()
        for i in range(2): count_at(feed, home, 2, 0, [], t + i)
        self.assertEqual(count_at(feed, home, 2, 0, [], t + 5)[0], 'full')
        self.assertEqual(count_at(feed, home, 2, 0, [], t + 86400 + 5), ('ok', 1))      # 隔天:惰性歸零

    def test_play_independent(self):
        home = fresh_agent(); t = day_start()
        count_at(feed, home, 9, 0, [], t)
        self.assertEqual(count_at(play, home, 9, 0, [], t + 1), ('ok', 1))


class CommandFlow(unittest.TestCase):
    def setUp(self):
        self.home = fresh_agent(); self.inj = Inj(); self.nt = Notif()
        self.h = router.CommandHandler(self.inj, self.nt)

    def put_item(self, mod='feed', n=1):
        m = feed if mod == 'feed' else play
        item_id = m.ITEMS[n - 1][1]; rel = m.item_sticker_rel(item_id)
        p = os.path.join(self.home, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b'x')
        return p

    def test_feed_ok_sends_sticker_and_injects(self):
        p = self.put_item('feed', 1)
        self.assertTrue(self.h.handle(make_msg('/feed 1')))
        self.assertEqual(self.nt.files[0], (p, 'sticker'))
        self.assertEqual(len(self.inj.calls), 1); self.assertIn('餵食互動', self.inj.calls[0])

    def test_bad_number_asks_again(self):
        self.h.handle(make_msg('/play'))
        self.assertTrue(any('玩耍物件的編號' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])

    def test_missing_assets_and_generating(self):
        self.h.handle(make_msg('/feed 1'))
        self.assertTrue(any('還沒有準備好餵食素材' in t for t in self.nt.texts))
        router._issue_stage_ticket(NAME); self.nt.texts.clear()
        self.h.handle(make_msg('/feed 1'))
        self.assertTrue(any('慢慢生成' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])

    def test_blocked_during_rotation_or_fix(self):
        self.put_item('play', 1)
        for flag in ('.rotation_flag', '.fix_flag'):
            fp = os.path.join(self.home, 'octo_cyberbrain', flag); open(fp, 'w').close()
            self.nt.texts.clear(); self.nt.files.clear()
            self.assertTrue(self.h.handle(make_msg('/play 1')))
            self.assertTrue(any('喚醒深海回音' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])
            os.remove(fp)

    def test_avatar_renew_abort_without_anything(self):
        self.h.handle(make_msg('/avatar_renew abort'))
        self.assertTrue(any('沒有進行中的重塑' in t for t in self.nt.texts))

    def test_avatar_renew_blocked_while_generating(self):
        router._issue_stage_ticket(NAME)
        self.h.handle(make_msg('/avatar_renew 要一個藍色的'))
        self.assertTrue(any('還在深海裡慢慢成形' in t for t in self.nt.texts))


def png_zip(extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('base.webm', b'webm'); z.writestr('emojis/happy.webm', b'webm')
        for k, v in (extra or {}).items(): z.writestr(k, v)
    return buf.getvalue()


def batch_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for k, v in files.items(): z.writestr(k, v)
    return buf.getvalue()


class Http(unittest.TestCase):
    def setUp(self):
        self.home = fresh_agent(); self.c = router.app.test_client()
        router.avatar_tokens[NAME] = {'token': 'tok', 'expires_at': router.datetime.now() + router.timedelta(minutes=5)}

    def upload_stage1(self, extra=None):
        return self.c.post('/api/internal/avatar/update', data={'agent_name': NAME, 'token': 'tok', 'archive': (io.BytesIO(png_zip(extra)), 'a.zip')},
                           content_type='multipart/form-data')

    def test_stage1_issues_ticket_and_clears_old_items(self):
        old = os.path.join(self.home, 'avatar/food/drink.webm'); open(old, 'wb').close()
        r = self.upload_stage1()
        self.assertEqual(r.status_code, 200); j = r.get_json(); self.assertIn('stage_ticket', j)
        self.assertFalse(os.path.exists(old))                        # 舊形象的素材已清掉,等階段二重建
        self.assertTrue(os.path.exists(os.path.join(self.home, 'avatar/base.webm')))

    def test_legacy_zip_with_items_gets_no_ticket(self):
        r = self.upload_stage1({'food/drink.webm': b'x'})
        self.assertEqual(r.status_code, 200); self.assertNotIn('stage_ticket', r.get_json())
        self.assertTrue(os.path.exists(os.path.join(self.home, 'avatar/food/drink.webm')))

    def stage(self, ticket, files, final=False, name=NAME):
        return self.c.post('/api/internal/avatar/stage', data={'agent_name': name, 'ticket': ticket, 'final': '1' if final else '0',
                           'archive': (io.BytesIO(batch_zip(files)), 'b.zip')}, content_type='multipart/form-data')

    def test_stage_upload_rules(self):
        t = self.upload_stage1().get_json()['stage_ticket']
        self.assertEqual(self.stage('wrong', {'food/drink.webm': b'x'}).status_code, 401)
        self.assertEqual(self.stage(t, {'../evil.webm': b'x'}).status_code, 400)
        self.assertEqual(self.stage(t, {'food/../../evil.webm': b'x'}).status_code, 400)
        self.assertEqual(self.stage(t, {'other/drink.webm': b'x'}).status_code, 400)
        self.assertEqual(self.stage(t, {'food/drink.txt': b'x'}).status_code, 400)
        self.assertEqual(self.stage(t, {'food/drink.webm': b'x' * (router.STAGE_MAX_FILE_BYTES + 1)}).status_code, 400)
        r = self.stage(t, {'food/drink.webm': b'ok', 'food/dango.webm': b'ok'})
        self.assertEqual(r.status_code, 200)
        with open(os.path.join(self.home, 'avatar/food/drink.webm'), 'rb') as f: self.assertEqual(f.read(), b'ok')
        self.assertFalse(os.path.exists(os.path.join(self.home, 'evil.webm')))
        self.assertTrue(router._stage_generating(NAME))

    def test_final_batch_invalidates_ticket(self):
        t = self.upload_stage1().get_json()['stage_ticket']
        self.assertEqual(self.stage(t, {'toy/pinwheel.webm': b'x'}, final=True).status_code, 200)
        self.assertEqual(self.stage(t, {'toy/pinwheel.webm': b'x'}).status_code, 401)
        self.assertFalse(router._stage_generating(NAME))

    def test_new_round_invalidates_old_ticket(self):
        t1 = self.upload_stage1().get_json()['stage_ticket']
        router.avatar_tokens[NAME] = {'token': 'tok', 'expires_at': router.datetime.now() + router.timedelta(minutes=5)}
        t2 = self.upload_stage1().get_json()['stage_ticket']
        self.assertNotEqual(t1, t2); self.assertEqual(self.stage(t1, {'toy/pinwheel.webm': b'x'}).status_code, 401)

    def test_abort_sets_flag_and_restores_backup(self):
        # 先有一份舊形象備份,再進入階段二後 abort
        h = router.CommandHandler(Inj(), Notif())
        base = os.path.join(self.home, 'avatar/base.webm')
        with open(base, 'wb') as f: f.write(b'old-avatar')
        r = self.upload_stage1(); self.assertEqual(r.status_code, 200)       # 備份舊形象、解包新形象、發憑證
        self.assertTrue(any(f.startswith('history_') for f in os.listdir(os.path.join(self.home, 'avatar'))))
        h.handle(make_msg('/avatar_renew abort'))
        self.assertTrue(os.path.exists(os.path.join(self.home, router.AVATAR_ABORT_FLAG)))
        with open(base, 'rb') as f: self.assertEqual(f.read(), b'old-avatar')       # 已還原
        self.assertFalse(router._stage_generating(NAME))

    def test_stale_abort_flag_is_cleared_when_next_round_gets_its_ticket(self):
        # 生成器以 Agent 帳號執行,刪不掉 router 帳號寫的中止旗標;殘留會讓下一輪階段二一啟動就被看門狗殺掉。router 發新憑證時要自己清掉。
        h = router.CommandHandler(Inj(), Notif())
        self.assertEqual(self.upload_stage1().status_code, 200)               # 第一輪:階段一成功,發憑證
        h.handle(make_msg('/avatar_renew abort'))                              # 中止:router 寫旗標
        flag = os.path.join(self.home, router.AVATAR_ABORT_FLAG)
        self.assertTrue(os.path.exists(flag))
        router.avatar_tokens[NAME] = {'token': 'tok', 'expires_at': router.datetime.now() + router.timedelta(minutes=5)}
        r = self.upload_stage1(); self.assertEqual(r.status_code, 200)         # 第二輪:階段一成功
        self.assertIn('stage_ticket', r.get_json())
        self.assertFalse(os.path.exists(flag))                                 # 旗標已被 router 清掉,階段二不會被立刻終止
        self.assertEqual(self.stage(r.get_json()['stage_ticket'], {'food/drink.webm': b'ok'}).status_code, 200)


class BuiltinMenu(unittest.TestCase):
    """setup config 的內建功能鍵要與 core 的 provision_agent_config.build_menu 對齊(深海能量與祝福卡除外)。"""
    AGENTS = [{'name': 'Alpha'}, {'name': 'Beta'}]

    def test_core_aligned_rows(self):
        import config_wizard
        menu = config_wizard.build_builtin_menu(self.AGENTS, {'switch_generic': False, 'debug_buttons': False})
        labels = [[b['label'] for b in row] for row in menu]
        self.assertEqual(labels, [['🐙 喚醒 Alpha', '🐙 喚醒 Beta'],
                                  ['☀️ 醒醒', '📖 說明書', '⏰ 喚醒任務', '🌊 奧可托狀態'],
                                  ['🎭 重塑形象', '🍮 餵食', '🎈 玩耍']])
        cmds = {b['label']: b['command'] for row in menu for b in row}
        self.assertEqual(cmds['☀️ 醒醒'], '/fix {input}'); self.assertEqual(cmds['🌊 奧可托狀態'], '/status')
        self.assertEqual(cmds['🍮 餵食'], '/feed {input}'); self.assertEqual(cmds['🎈 玩耍'], '/play {input}')
        avatar = [b for row in menu for b in row if b['label'] == '🎭 重塑形象'][0]
        self.assertIn('abort', avatar['prompt'])
        self.assertNotIn('能量', str(menu)); self.assertNotIn('祝福卡', str(menu))      # 深海能量只有 core 有;祝福卡尚未移植

    def test_public_extras_are_last_and_optional(self):
        import config_wizard
        full = config_wizard.build_builtin_menu(self.AGENTS, {})
        self.assertEqual([b['label'] for b in full[-1]], ['📸 狀態擷取', '🔍 健檢', '🛑 中斷'])
        off = config_wizard.build_builtin_menu(self.AGENTS, {'debug_buttons': False, 'feed_play_buttons': False, 'avatar_renew_button': False,
                                                              'system_buttons': False, 'agent_action_buttons': False})
        self.assertEqual(off, [])

    def test_every_button_command_has_a_handler(self):
        import config_wizard
        with open(os.path.join(WORK, 'octo_router.py'), encoding='utf-8') as f: src = f.read()
        for row in config_wizard.build_builtin_menu(self.AGENTS, {'switch_generic': True}):
            for b in row:
                cmd = b['command'].split()[0]
                self.assertIn(cmd, src, f"{b['label']} 的指令 {cmd} 在 router 找不到處理")

    def test_docker_generator_uses_the_same_menu(self):
        import config_wizard, importlib.util
        spec = importlib.util.spec_from_file_location('gen_cfg', os.path.join(WORK, 'docker-deploy', 'generate_config.py'))
        gen = importlib.util.module_from_spec(spec); spec.loader.exec_module(gen)
        gen.user = 'tester'      # generate_config 讀的 user 是腳本主程式設的模組變數(既有寫法),測試直接補上
        cfg = gen.generate_config('inst', 'Alpha:pi:work:desc|||Beta:claude:play:desc')
        expected = config_wizard.build_builtin_menu(cfg['agents'], {'switch_generic': True, 'debug_buttons': True})
        self.assertEqual(cfg['menu'], expected)
        self.assertEqual([b['label'] for b in cfg['menu'][1]], ['☀️ 醒醒', '📖 說明書', '⏰ 喚醒任務', '🌊 奧可托狀態'])


if __name__ == '__main__':
    try:
        unittest.main(verbosity=2, exit=False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
