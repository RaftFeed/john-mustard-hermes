"""GET /api/plugins/john/agenda through the real pinned Hermes server, login included."""

import base64
from contextlib import closing
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

PASSWORD = 'fixture horse battery'
HOUR = 3600000
DAY = 24 * HOUR
LONG = 'Line one\n' + 'x' * 500 + '\nhttps://example.com/a?b=1'


def bearer(app, username):
    """Sign in the way the desktop app does and return the token from /auth/native/token."""
    from starlette.testclient import TestClient
    client = TestClient(app, base_url='http://127.0.0.1')
    verifier = 'v' * 64
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    client.get('/auth/native/authorize', follow_redirects=False, params={
        'provider': 'basic', 'code_challenge': challenge, 'code_challenge_method': 'S256',
        'redirect_uri': 'http://127.0.0.1:50000/callback', 'state': 's'})
    landing = client.post('/auth/password-login', json={
        'provider': 'basic', 'username': username, 'password': PASSWORD}).json()['next']
    code = parse_qs(urlsplit(landing).query)['code'][0]
    return client.post('/auth/native/token', json={'code': code, 'code_verifier': verifier}).json()['access_token']


def serve_and_ask():
    """Child process: Hermes reads its profile and mounts plugins while it is imported."""
    from hermes_cli import web_server
    from hermes_cli.dashboard_auth import clear_providers, register_provider
    from plugins.dashboard_auth.basic import BasicAuthProvider, hash_password
    from starlette.testclient import TestClient
    from tui_gateway.methods_browser_control import _principal_digest
    app = web_server.app
    app.state.auth_required = True
    tokens = {}
    for name in ('owner', 'someone'):
        clear_providers()
        register_provider(BasicAuthProvider(username=name, password_hash=hash_password(PASSWORD), secret=b's' * 32))
        tokens[name] = bearer(app, name)
    client = TestClient(app, base_url='http://127.0.0.1')

    def ask(token=None, query=''):
        headers = {'Authorization': 'Bearer ' + token} if token else {}
        answer = client.get('/api/plugins/john/agenda' + query, headers=headers)
        return [answer.status_code, answer.json()]

    result = {'untrusted': ask(tokens['owner'])}
    os.environ['JOHN_DESKTOP_PRINCIPAL'] = _principal_digest({'user_id': 'owner', 'provider': 'basic'})
    result.update(owner=ask(tokens['owner']), someone=ask(tokens['someone']), nobody=ask(), forged=ask('forged'),
                  other_profile=ask(tokens['owner'], '?profile=default'))
    print('RESULT ' + json.dumps(result), file=sys.__stdout__, flush=True)


@unittest.skipUnless(find_spec('ruamel') and not os.environ.get('JOHN_SKIP_HERMES_TESTS'), 'Needs the pinned Hermes.')
class DesktopAgendaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import upstream
        import test_store_compatibility as legacy
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)
        sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
        from john.identity import Caller
        from john.personal_wa_triage import ensure_personal_wa_bot_tables
        from john.store import Store, now_ms
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix='john-desktop-agenda-')))
        home = cls.root / 'home/profiles/owner'
        database = cls.root / 'bot.db'
        shutil.copyfile(legacy.LegacyStoreTests.fixture, database)
        env = f'JOHN_DB_PATH={database.as_posix()}\nJOHN_OWNER_IDS=15551230001,90001@lid\n'
        for profile in (home, home.parents[1]):
            shutil.copytree(Path(__file__).parents[1] / 'plugins/john', profile / 'plugins/john',
                            ignore=shutil.ignore_patterns('__pycache__'))
            (profile / 'config.yaml').write_text('plugins:\n  enabled: [john]\n', encoding='utf-8')
            (profile / '.env').write_text(env, encoding='utf-8')

        cls.now = now = now_ms()
        owner = Caller('90001@lid', ('90001@lid', '15551230001@s.whatsapp.net'), True)
        other = Caller('15551239999@s.whatsapp.net', ('15551239999@s.whatsapp.net',))
        with closing(Store(database)) as store:
            with store.db:
                store.db.execute('DELETE FROM todos')
                store.db.execute('DELETE FROM reminders')
            add = store.add_task
            cls.ids = {'late': add(owner, 'Late', deadline=now - DAY)['id'],
                       'open': add(owner, 'Open', description=LONG)['id'],
                       'older': add(owner, 'Older', description='Bring ID | WA #1 (Study_group)')['id'],
                       'hidden': add(owner, 'Hidden')['id']}
            done = add(owner, 'Done, deadline ahead', deadline=now + DAY)
            store.update_task(owner, done['id'], {'done': True})
            add(other, 'Not the owner')

            def event(caller, title, at, **extra):
                return store.add_reminder(caller, title, at - HOUR, task_type='acara', event_at=at, **extra)['id']

            cls.ids['weekly'] = event(owner, 'Weekly\n' + LONG, now - DAY, recurrence='weekly')
            cls.ids['soon'] = event(owner, 'Soon', now + 2 * DAY)
            event(owner, 'Past', now - DAY)
            event(other, 'Not the owner', now + DAY)
            store.add_reminder(owner, 'Plain reminder', now + DAY)
            ensure_personal_wa_bot_tables(store.db)
            with store.db:
                for table, name, chat in (('todos', 'open', '#Family_trip'), ('reminders', 'soon', 'Campus'),
                                          ('todos', 'hidden', '120363000000000001@g.us')):
                    store.db.execute(
                        'INSERT INTO personal_wa_actions(action_type, target_table, target_id, source_chat_id,'
                        ' source_chat_name, created_at) VALUES (?,?,?,?,?,?)',
                        ('create_todo', table, cls.ids[name], '120363000000000001@g.us', chat, now))

        code = ('import sys; sys.path[:0] = sys.argv[1:3]; import hermes_bootstrap; '
                'from test_desktop_agenda import serve_and_ask; serve_and_ask()')
        child = subprocess.run(
            [sys.executable, '-c', code, str(upstream.SOURCE), str(Path(__file__).resolve().parent)],
            env={**os.environ, 'HERMES_HOME': str(home), 'JOHN_DESKTOP_PRINCIPAL': ''}, cwd=cls.root,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', timeout=120)
        lines = [line for line in child.stdout.splitlines() if line.startswith('RESULT ')]
        if not lines:
            raise AssertionError(child.stdout[-4000:])
        cls.answers, cls.output = json.loads(lines[0][7:]), child.stdout.replace(lines[0], '')

    def test_owner_reads_open_tasks_and_next_occurrences_only(self):
        def item(name, title, when, details='', repeats=None, source=''):
            return {'id': self.ids[name], 'title': title, **when,
                    'details': details, 'repeats': repeats, 'source': source}

        status, answer = self.answers['owner']
        self.assertEqual(status, 200)
        self.assertEqual(answer, {
            'tasks': [item('late', 'Late', {'due': self.now - DAY}),
                      item('open', 'Open', {'due': None}, LONG, source='Family trip'),
                      item('older', 'Older', {'due': None}, 'Bring ID', source='Study group'),
                      item('hidden', 'Hidden', {'due': None})],
            'events': [item('soon', 'Soon', {'at': self.now + 2 * DAY}, source='Campus'),
                       item('weekly', 'Weekly', {'at': self.now + 6 * DAY}, LONG, 'weekly')]})
        self.assertNotIn('@g.us', json.dumps(answer))

    def test_no_login_is_401(self):
        self.assertEqual([self.answers[who][0] for who in ('nobody', 'forged')], [401, 401])

    def test_any_other_login_is_403(self):
        for who in ('someone', 'untrusted'):
            self.assertEqual(self.answers[who], [403, {'detail': 'Forbidden'}], who)

    def test_other_profile_is_refused(self):
        self.assertIn(self.answers['other_profile'][0], (401, 403), self.answers['other_profile'])

    def test_titles_stay_out_of_the_log(self):
        for title in ('Late', 'Weekly', 'Soon', 'Line one', 'Family trip'):
            self.assertNotIn(title, self.output)


if __name__ == '__main__':
    unittest.main()
