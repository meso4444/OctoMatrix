#!/usr/bin/env python3
"""Unit and integration tests for feeding/play (feed, play) and the staged avatar assets (resume ticket, staged upload, abort).

Usage: python3 tests/test_feed_play.py
The tests run inside a temporary copy of the project (the router writes .router_port when imported, so the original directory is not polluted),
and all Agent directories are in the temp directory; the real environment is never touched.
"""
import io, os, shutil, sys, tempfile, time, types, unittest, zipfile, importlib

SRC = os.environ.get('OCTO_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # OCTO_REPO can point to the core directory; the Http tests apply to it as well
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
    """Timestamp of today 00:01 local time: all simulated times fall within the same day, so they never cross a day boundary because the real time is close to midnight (try_count resets lazily by date)."""
    lt = time.localtime(); return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 1, 0, 0, 0, -1))


def count_at(mod, home, limit, cool, counts, ts):
    """Call try_count with the simulated time ts and align the count file's mtime to ts (try_count judges cooldown and reset by mtime, and the real mtime would be "now")."""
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
        self.assertEqual([r[0] for r in res], ['ok', 'ok', 'cooldown', 'cooldown', 'cooldown', 'cooldown'])   # cooldown after 2 completions; a cooldown is not counted
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 4000), ('ok', 3))
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 8000), ('ok', 4))
        self.assertEqual(count_at(feed, home, 4, 3600, [2], t + 12000)[0], 'full')

    def test_lazy_reset_next_day(self):
        home = fresh_agent(); t = day_start()
        for i in range(2): count_at(feed, home, 2, 0, [], t + i)
        self.assertEqual(count_at(feed, home, 2, 0, [], t + 5)[0], 'full')
        self.assertEqual(count_at(feed, home, 2, 0, [], t + 86400 + 5), ('ok', 1))      # next day: lazy reset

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
        self.assertEqual(len(self.inj.calls), 1); self.assertIn('Feeding interaction', self.inj.calls[0])

    def test_bad_number_asks_again(self):
        self.h.handle(make_msg('/play'))
        self.assertTrue(any('number of the item to play with' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])

    def test_missing_assets_and_generating(self):
        self.h.handle(make_msg('/feed 1'))
        self.assertTrue(any('no feeding assets ready yet' in t for t in self.nt.texts))
        router._issue_stage_ticket(NAME); self.nt.texts.clear()
        self.h.handle(make_msg('/feed 1'))
        self.assertTrue(any('slowly being generated' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])

    def test_blocked_during_rotation_or_fix(self):
        self.put_item('play', 1)
        for flag in ('.rotation_flag', '.fix_flag'):
            fp = os.path.join(self.home, 'octo_cyberbrain', flag); open(fp, 'w').close()
            self.nt.texts.clear(); self.nt.files.clear()
            self.assertTrue(self.h.handle(make_msg('/play 1')))
            self.assertTrue(any('waking the deep-sea echoes' in t for t in self.nt.texts)); self.assertEqual(self.inj.calls, [])
            os.remove(fp)

    def test_avatar_renew_abort_without_anything(self):
        self.h.handle(make_msg('/avatar_renew abort'))
        self.assertTrue(any('no reshape in progress' in t for t in self.nt.texts))

    def test_avatar_renew_blocked_while_generating(self):
        router._issue_stage_ticket(NAME)
        self.h.handle(make_msg('/avatar_renew a blue one'))
        self.assertTrue(any('still taking shape in the deep sea' in t for t in self.nt.texts))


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
        self.assertFalse(os.path.exists(old))                        # the old avatar's assets are cleared, waiting for stage two to rebuild them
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
        # first there is a backup of the old avatar, then abort after entering stage two
        h = router.CommandHandler(Inj(), Notif())
        base = os.path.join(self.home, 'avatar/base.webm')
        with open(base, 'wb') as f: f.write(b'old-avatar')
        r = self.upload_stage1(); self.assertEqual(r.status_code, 200)       # back up the old avatar, unpack the new avatar, issue the ticket
        self.assertTrue(any(f.startswith('history_') for f in os.listdir(os.path.join(self.home, 'avatar'))))
        h.handle(make_msg('/avatar_renew abort'))
        self.assertTrue(os.path.exists(os.path.join(self.home, router.AVATAR_ABORT_FLAG)))
        with open(base, 'rb') as f: self.assertEqual(f.read(), b'old-avatar')       # restored
        self.assertFalse(router._stage_generating(NAME))

    def test_stale_abort_flag_is_cleared_when_next_round_gets_its_ticket(self):
        # The generator runs under the Agent account and cannot delete the abort flag written by the router account; a leftover would make the watchdog kill the next round's stage two as soon as it starts. The router must clear it itself when it issues a new ticket.
        h = router.CommandHandler(Inj(), Notif())
        self.assertEqual(self.upload_stage1().status_code, 200)               # round one: stage one succeeds, ticket issued
        h.handle(make_msg('/avatar_renew abort'))                              # abort: the router writes the flag
        flag = os.path.join(self.home, router.AVATAR_ABORT_FLAG)
        self.assertTrue(os.path.exists(flag))
        router.avatar_tokens[NAME] = {'token': 'tok', 'expires_at': router.datetime.now() + router.timedelta(minutes=5)}
        r = self.upload_stage1(); self.assertEqual(r.status_code, 200)         # round two: stage one succeeds
        self.assertIn('stage_ticket', r.get_json())
        self.assertFalse(os.path.exists(flag))                                 # the flag has been cleared by the router, so stage two is not terminated right away
        self.assertEqual(self.stage(r.get_json()['stage_ticket'], {'food/drink.webm': b'ok'}).status_code, 200)


class BuiltinMenu(unittest.TestCase):
    """The built-in function buttons of the setup config must be aligned with core's provision_agent_config.build_menu (except deep-sea energy and the blessing card)."""
    AGENTS = [{'name': 'Alpha'}, {'name': 'Beta'}]

    def test_core_aligned_rows(self):
        import config_wizard
        menu = config_wizard.build_builtin_menu(self.AGENTS, {'switch_generic': False, 'debug_buttons': False})
        labels = [[b['label'] for b in row] for row in menu]
        self.assertEqual(labels, [['🐙 Wake Alpha', '🐙 Wake Beta'],
                                  ['☀️ Wake Up', '📖 Help', '⏰ Awake Tasks', '🌊 Octo Status'],
                                  ['🎭 Reshape Avatar', '🍮 Feed', '🎈 Play']])
        cmds = {b['label']: b['command'] for row in menu for b in row}
        self.assertEqual(cmds['☀️ Wake Up'], '/fix {input}'); self.assertEqual(cmds['🌊 Octo Status'], '/status')
        self.assertEqual(cmds['🍮 Feed'], '/feed {input}'); self.assertEqual(cmds['🎈 Play'], '/play {input}')
        avatar = [b for row in menu for b in row if b['label'] == '🎭 Reshape Avatar'][0]
        self.assertIn('abort', avatar['prompt'])
        self.assertNotIn('Energy', str(menu)); self.assertNotIn('Blessing', str(menu))      # deep-sea energy exists only in core; the blessing card has not been ported

    def test_public_extras_are_last_and_optional(self):
        import config_wizard
        full = config_wizard.build_builtin_menu(self.AGENTS, {})
        self.assertEqual([b['label'] for b in full[-1]], ['📸 Capture Status', '🔍 Health Check', '🛑 Interrupt'])
        off = config_wizard.build_builtin_menu(self.AGENTS, {'debug_buttons': False, 'feed_play_buttons': False, 'avatar_renew_button': False,
                                                              'system_buttons': False, 'agent_action_buttons': False})
        self.assertEqual(off, [])

    def test_every_button_command_has_a_handler(self):
        import config_wizard
        with open(os.path.join(WORK, 'octo_router.py'), encoding='utf-8') as f: src = f.read()
        for row in config_wizard.build_builtin_menu(self.AGENTS, {'switch_generic': True}):
            for b in row:
                cmd = b['command'].split()[0]
                self.assertIn(cmd, src, f"the command {cmd} of {b['label']} has no handler in the router")

    def test_docker_generator_uses_the_same_menu(self):
        import config_wizard, importlib.util
        spec = importlib.util.spec_from_file_location('gen_cfg', os.path.join(WORK, 'docker-deploy', 'generate_config.py'))
        gen = importlib.util.module_from_spec(spec); spec.loader.exec_module(gen)
        gen.user = 'tester'      # the user read by generate_config is a module variable set by the script's main program (existing style); the test just supplies it
        cfg = gen.generate_config('inst', 'Alpha:pi:work:desc|||Beta:claude:play:desc')
        expected = config_wizard.build_builtin_menu(cfg['agents'], {'switch_generic': True, 'debug_buttons': True})
        self.assertEqual(cfg['menu'], expected)
        self.assertEqual([b['label'] for b in cfg['menu'][1]], ['☀️ Wake Up', '📖 Help', '⏰ Awake Tasks', '🌊 Octo Status'])


if __name__ == '__main__':
    try:
        unittest.main(verbosity=2, exit=False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
