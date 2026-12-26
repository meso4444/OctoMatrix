#!/usr/bin/env python3
"""Tests for avatar parameters: the shared validation module, the parameter file the generator writes, the router read-back API, and website injection of /avatar_renew (result field and silence).

Usage: python3 tests/test_avatar_params.py
Runs in a temporary copy of the project (the router writes .router_port on import); all Agent directories live in the temp dir, the real environment is untouched.
"""
import io, json, os, shutil, sys, tempfile, types, unittest, zipfile, importlib
from unittest import mock

SRC = os.environ.get('OCTO_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='octo_avparams_')
WORK = os.path.join(TMP, 'repo')
shutil.copytree(SRC, WORK, ignore=shutil.ignore_patterns('.git', '__pycache__', 'node_modules', '*.log', 'tests'))
sys.path.insert(0, WORK)
sys.path.insert(0, os.path.join(WORK, 'tools', 'avatar'))
os.chdir(WORK)
router = importlib.import_module('octo_router')
import octo_avatar_params as P  # noqa: E402

AGENTS_DIR = os.path.join(TMP, 'agent_home')
router.AGENT_HOME_BASE = AGENTS_DIR
router.AGENTS[:] = [{'name': 'Tester'}]
NAME = 'Tester'
GOOD = {"v": 1, "cv": P.catalog_version(), "color": [28, 60, 95], "shape": "default", "headgear": "tophat", "eyewear": "monocle",
        "item_r": "key", "item_l": "telescope", "blush": "oval", "gold": True}


class Inj:
    def __init__(self): self.calls = []
    def inject(self, content, agent_name, interrupt_first=False): self.calls.append(content); return True
    def check_session(self, name): return True


class Notif:
    def __init__(self): self.texts = []; self.files = []
    def notify(self, source, tmpl, ctx=None, **kw): self.texts.append((ctx or {}).get('content', '')); return True
    def notify_file(self, source, path, file_type='document', **kw): self.files.append((path, file_type)); return True


def write(path, text):
    with open(path, 'w') as f:
        f.write(text)


def fresh_agent():
    home = os.path.join(AGENTS_DIR, NAME)
    shutil.rmtree(home, ignore_errors=True)
    for d in ('avatar', 'avatar/emojis', 'avatar/food', 'avatar/toy', 'avatar_state', 'octo_cyberbrain'):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    router.avatar_stage_tickets.clear(); router.avatar_tokens.clear(); router.COMMAND_COOLDOWNS.clear()
    return home


class Validator(unittest.TestCase):
    def test_good_params_roundtrip(self):
        out, errs = P.validate(GOOD)
        self.assertEqual(errs, []); self.assertEqual(out, GOOD)
        self.assertEqual(P.parse_and_validate(P.dumps(out))[0], GOOD)
        self.assertNotIn('\n', P.dumps(out))

    def test_rejects_unknown_ids_and_fields(self):
        for key, val in (('headgear', 'zzz'), ('eyewear', 'sunglasses'), ('item_r', 'sword9'), ('item_l', 7), ('blush', 'x'), ('shape', 'dog')):
            out, errs = P.validate(dict(GOOD, **{key: val}))
            self.assertIsNone(out, key); self.assertTrue(any(key in e for e in errs), (key, errs))
        out, errs = P.validate(dict(GOOD, name='Bob', ext={}))
        self.assertIsNone(out); self.assertEqual(sum('is not an allowed field' in e for e in errs), 2)

    def test_types_and_ranges(self):
        for color in ([1, 2], [1, 2, 3, 4], [1, 2, 256], [-1, 0, 0], [1.5, 2, 3], [True, 0, 0], 'red'):
            self.assertIsNone(P.validate(dict(GOOD, color=color))[0], color)
        self.assertIsNone(P.validate(dict(GOOD, gold=1))[0]); self.assertIsNone(P.validate(dict(GOOD, v=2))[0]); self.assertIsNone(P.validate(dict(GOOD, v=True))[0])
        self.assertIsNone(P.validate(dict(GOOD, cv='bad cv!'))[0])
        self.assertIsNotNone(P.validate({k: v for k, v in GOOD.items() if k != 'cv'})[0])       # cv may be omitted
        self.assertIsNone(P.validate({k: v for k, v in GOOD.items() if k != 'blush'})[0])        # the other fields are required
        self.assertIsNone(P.validate([1, 2])[0]); self.assertIsNone(P.parse_and_validate('not json')[0]); self.assertIsNone(P.parse_and_validate('x' * 5000)[0])

    def test_shape_decides_what_headgear_means(self):
        self.assertIsNotNone(P.validate(dict(GOOD, shape='cat', headgear='cat_round_black'))[0])
        self.assertIsNotNone(P.validate(dict(GOOD, shape='devil', headgear='devil_fire'))[0])
        self.assertIsNone(P.validate(dict(GOOD, shape='default', headgear='cat_round_black'))[0])      # a style id cannot be used with the default shape
        self.assertIsNone(P.validate(dict(GOOD, shape='cat', headgear='tophat'))[0])                   # a plain headgear cannot be used with the cat shape
        self.assertIsNone(P.validate(dict(GOOD, shape='devil', headgear='cat_round_black'))[0])

    def test_catalog_matches_generator(self):
        """avatar_catalog.json must match the generator's current options; rerun export_avatar_catalog.py after the generator gains accessories."""
        import export_avatar_catalog as ex
        fresh = ex.build(); cur = P.load_catalog()
        for k in ('headgear', 'item', 'eyewear', 'blush', 'shape', 'cat_style', 'devil_style'):
            self.assertEqual(fresh[k], cur[k], f'{k} differs from the generator; run python3 tools/avatar/export_avatar_catalog.py')

    def test_generator_command(self):
        cmd = P.generator_command(GOOD)
        self.assertEqual(cmd, 'python3 toolbox/octo_generator.py --color 28 60 95 --shape default --headgear tophat --eyewear monocle --item_r key --item_l telescope --blush_style oval --gold')
        self.assertNotIn('--gold', P.generator_command(dict(GOOD, gold=False)))


class GeneratorWritesParams(unittest.TestCase):
    def test_stage1_zip_contains_params_matching_args(self):
        import octo_generator as g
        sent = {}
        def fake_sticker(**kw): write(kw['out_webm'], 'webm')
        def fake_post(url, files=None, data=None, timeout=None):
            sent['zip'] = files['archive'][1]; sent['data'] = data
            return types.SimpleNamespace(status_code=200, json=lambda: {})
        with mock.patch.object(g, 'generate_sticker', fake_sticker), mock.patch.object(g.requests, 'post', fake_post), \
                mock.patch.object(g, '_get_agent_info_cwd', lambda: (NAME, os.path.join(AGENTS_DIR, NAME))), \
                mock.patch.object(g, '_get_router_port', lambda home: 12210), mock.patch.object(g, '_pin_to_one_cpu', lambda: None):
            g.generate_all_avatars(body_rgb=(28, 60, 95), eyewear='monocle', headgear='tophat', item_r='key', item_l='telescope',
                                   blush_style='oval', has_gold=True, token='t', shape='default')
        z = zipfile.ZipFile(io.BytesIO(sent['zip']))
        self.assertIn('avatar_params.json', z.namelist()); self.assertIn('base.webm', z.namelist())
        params, errs = P.parse_and_validate(z.read('avatar_params.json'))
        self.assertEqual(errs, []); self.assertEqual(params, GOOD)

    def test_without_params_module_generation_still_works(self):
        import octo_generator as g
        sent = {}
        def fake_sticker(**kw): write(kw['out_webm'], 'webm')
        def fake_post(url, files=None, data=None, timeout=None):
            sent['zip'] = files['archive'][1]; return types.SimpleNamespace(status_code=200, json=lambda: {})
        with mock.patch.object(g, '_avatar_params', None), mock.patch.object(g, 'generate_sticker', fake_sticker), mock.patch.object(g.requests, 'post', fake_post), \
                mock.patch.object(g, '_get_agent_info_cwd', lambda: (NAME, os.path.join(AGENTS_DIR, NAME))), \
                mock.patch.object(g, '_get_router_port', lambda home: 12210), mock.patch.object(g, '_pin_to_one_cpu', lambda: None):
            g.generate_all_avatars(token='t')
        self.assertNotIn('avatar_params.json', zipfile.ZipFile(io.BytesIO(sent['zip'])).namelist())


class ReadBackApi(unittest.TestCase):
    def setUp(self):
        self.home = fresh_agent(); self.c = router.app.test_client()
        self.path = os.path.join(self.home, 'avatar', 'avatar_params.json')

    def test_unknown_agent_none_valid_invalid(self):
        self.assertEqual(self.c.get('/api/internal/avatar/params?agent=Nobody').status_code, 400)
        self.assertEqual(self.c.get('/api/internal/avatar/params').status_code, 400)
        r = self.c.get(f'/api/internal/avatar/params?agent={NAME}'); self.assertEqual((r.status_code, r.get_json()), (404, {'status': 'none'}))
        write(self.path, P.dumps(GOOD) + '\n')
        r = self.c.get(f'/api/internal/avatar/params?agent={NAME}'); j = r.get_json()
        self.assertEqual(r.status_code, 200); self.assertEqual(j['params'], GOOD); self.assertEqual(j['agent'], NAME); self.assertEqual(j['cv'], GOOD['cv'])
        self.assertAlmostEqual(j['updated_at'], os.path.getmtime(self.path), delta=2)
        write(self.path, json.dumps(dict(GOOD, headgear='zzz', name='Bob')))
        r = self.c.get(f'/api/internal/avatar/params?agent={NAME}'); self.assertEqual(r.status_code, 422); self.assertEqual(r.get_json()['status'], 'invalid')
        self.assertTrue(any('headgear' in e for e in r.get_json()['errors']))
        write(self.path, 'x' * 6000)
        self.assertEqual(self.c.get(f'/api/internal/avatar/params?agent={NAME}').status_code, 422)

    def test_normalised_output_drops_nothing_and_adds_nothing(self):
        write(self.path, json.dumps(GOOD))
        self.assertEqual(self.c.get(f'/api/internal/avatar/params?agent={NAME}').get_json()['params'], GOOD)

    def test_symlink_is_not_followed(self):
        other = os.path.join(TMP, 'other.json'); write(other, P.dumps(GOOD))
        os.symlink(other, self.path)
        self.assertEqual(self.c.get(f'/api/internal/avatar/params?agent={NAME}').status_code, 404)

    def test_upload_with_params_file_lands_and_reads_back(self):
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, 'w') as z:
            z.writestr('base.webm', b'x'); z.writestr('emojis/happy.webm', b'x'); z.writestr('avatar_params.json', P.dumps(GOOD))
        r = self.c.post('/api/internal/avatar/update', data={'agent_name': NAME, 'token': '', 'archive': (io.BytesIO(zbuf.getvalue()), 'a.zip')}, content_type='multipart/form-data')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get(f'/api/internal/avatar/params?agent={NAME}').get_json()['params'], GOOD)


class WebsiteInject(unittest.TestCase):
    def setUp(self):
        self.home = fresh_agent(); self.inj = Inj(); self.nt = Notif()
        router.handler = router.CommandHandler(self.inj, self.nt); self.c = router.app.test_client()
        self.tmux = []
        self.p1 = mock.patch.object(router.subprocess, 'run', lambda *a, **k: self.tmux.append(a[0]) or types.SimpleNamespace(returncode=0, stdout='', stderr=''))
        self.p2 = mock.patch.object(router.time, 'sleep', lambda s: None)
        self.p1.start(); self.p2.start()
        self.addCleanup(self.p1.stop); self.addCleanup(self.p2.stop)

    def post(self, content, source='website'):
        return self.c.post('/inject', json={'source': source, 'user_id': 'website', 'username': 'Website', 'content': content, 'metadata': {'target_agent': NAME}})

    def pasted(self):
        return ' '.join(' '.join(c) for c in self.tmux if '-l' in c)

    def test_accepted_is_silent_and_prompt_carries_the_params(self):
        r = self.post('/avatar_renew ' + P.dumps(GOOD)); j = r.get_json()
        self.assertEqual((r.status_code, j['status'], j['result']), (200, 'success', 'accepted'))
        self.assertEqual(self.nt.texts, [])                                 # completely silent towards the user
        self.assertIn(P.dumps(GOOD), self.pasted()); self.assertIn('--blush_style', self.pasted()); self.assertIn(NAME in router.avatar_tokens and router.avatar_tokens[NAME]['token'], self.pasted())
        ls = os.path.join(router.script_dir, '.last_source')
        if os.path.exists(ls):
            with open(ls) as f:
                self.assertNotIn('website', f.read())               # website injection does not count as the user's channel

    def test_cooldown_generating_blocked_are_reported_not_announced(self):
        self.post('/avatar_renew ' + P.dumps(GOOD)); self.nt.texts.clear()
        self.assertEqual(self.post('/avatar_renew ' + P.dumps(GOOD)).get_json()['result'], 'cooldown')
        router.COMMAND_COOLDOWNS.clear(); router._issue_stage_ticket(NAME)
        self.assertEqual(self.post('/avatar_renew ' + P.dumps(GOOD)).get_json()['result'], 'generating')
        router.avatar_stage_tickets.clear(); router.COMMAND_COOLDOWNS.clear()
        fp = os.path.join(self.home, 'octo_cyberbrain', '.fix_flag'); open(fp, 'w').close()
        self.assertEqual(self.post('/avatar_renew ' + P.dumps(GOOD)).get_json()['result'], 'blocked')
        self.assertEqual(self.nt.texts, []); self.assertEqual(self.nt.files, [])      # no cooling-down / busy / sleepy sticker

    def test_other_sources_unchanged(self):
        j = self.post('/avatar_renew make me blue', source='telegram').get_json()
        self.assertEqual(j, {'status': 'success'}); self.assertTrue(any('Assigned' in t for t in self.nt.texts))
        router.COMMAND_COOLDOWNS.clear(); self.nt.texts.clear(); router._issue_stage_ticket(NAME)
        self.assertEqual(self.post('/avatar_renew x', source='telegram').get_json(), {'status': 'success'}); self.assertTrue(any('taking shape' in t for t in self.nt.texts))

    def test_prompt_hint_exists_and_template_still_formats(self):
        import config
        text = config.AVATAR_RENEW_PROMPT.format(token='T', requirement=P.dumps(GOOD))
        self.assertIn('--blush_style', text); self.assertIn(P.dumps(GOOD), text); self.assertIn('do not change your own name', text)


class SeedInjection(unittest.TestCase):
    """Subscription init: the octopus's avatar_params in config is validated and injected into the spec-generation prompt, only when it has no avatar yet."""
    def setUp(self):
        import setup_agent_env as env
        self.env = env; self.home = fresh_agent(); shutil.rmtree(os.path.join(self.home, 'avatar'))
        os.makedirs(os.path.join(self.home, 'avatar'))

    def block(self, cfg):
        return self.env.avatar_seed_block(dict({'name': NAME}, **cfg), WORK, self.home)

    def test_valid_params_give_exact_command(self):
        b = self.block({'avatar_params': GOOD})
        self.assertIn(P.dumps(GOOD), b); self.assertIn(P.generator_command(GOOD), b); self.assertIn('does not require a token', b); self.assertIn('do not change your own name', b)

    def test_nothing_when_missing_invalid_or_already_has_avatar(self):
        self.assertEqual(self.block({}), ''); self.assertEqual(self.block({'avatar_params': None}), '')
        self.assertEqual(self.block({'avatar_params': dict(GOOD, headgear='zzz')}), '')
        self.assertEqual(self.block({'avatar_params': dict(GOOD, name='Bob')}), '')          # names are not accepted
        for f in ('base.webm', 'base.png'):
            p = os.path.join(self.home, 'avatar', f); write(p, 'x')
            self.assertEqual(self.block({'avatar_params': GOOD}), '', f); os.remove(p)       # a /fix restart does not regenerate
        self.assertNotEqual(self.block({'avatar_params': GOOD}), '')

    def test_template_section_is_replaced_in_place(self):
        with open(os.path.join(WORK, 'agent_rule_gen_template.txt'), encoding='utf-8') as f:
            tpl = f.read()
        out = self.env.with_avatar_seed(tpl, self.block({'avatar_params': GOOD}))
        head, _, tail = out.partition(self.env.AVATAR_TASK_MARKER)
        self.assertEqual(head, tpl.split(self.env.AVATAR_TASK_MARKER, 1)[0])                 # everything before the marker is untouched
        self.assertIn(P.generator_command(GOOD), tail); self.assertNotIn('follow the guidance in ./knowledge/AGENT_AVATAR_GUIDE.md to generate your avatar', tail)
        self.assertEqual(self.env.with_avatar_seed(tpl, ''), tpl)                            # no seed keeps the original text


if __name__ == '__main__':
    try:
        unittest.main(verbosity=2, exit=False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
