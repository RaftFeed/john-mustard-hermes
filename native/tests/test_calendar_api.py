from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import calendar_api as api


class CalendarHTTP(unittest.TestCase):
    @patch.object(api, 'google_request')
    def test_pages_etag_and_redaction(self, http):
        client = api.CalendarAPI('a/b', {})
        http.side_effect = [dict(accessRole='owner', items=[{'id': 'a'}], nextPageToken='second'),
                            dict(accessRole='owner', items=[{'id': 'b'}], nextSyncToken='cursor'), {}]
        events, cursor = client.changes('old')
        self.assertEqual(set(events), {'a', 'b'})
        self.assertEqual(cursor, 'cursor')
        self.assertIn('pageToken=second', http.call_args.args[1])
        self.assertIn('syncToken=old', http.call_args.args[1])
        client.write('id', {'summary': 'text'}, '"etag"')
        method, url, _, headers = http.call_args.args
        self.assertEqual(method, 'PATCH')
        self.assertIn('a%2Fb/events/id', url)
        self.assertEqual(headers['If-Match'], '"etag"')
        for code in (401, 403, 409, 410, 412, 429, 500):
            http.side_effect = RuntimeError(f'Google HTTP {code}')
            with self.assertRaises(api.CalendarError) as caught:
                client.changes('secret')
            self.assertEqual(caught.exception.status, code)
            self.assertNotIn('secret', str(caught.exception))

    @patch.object(api, 'google_request')
    def test_oauth_scope_and_owner(self, http):
        token = {'scope': ' '.join(api.SCOPES), 'access_token': 'fixture'}
        http.side_effect = [dict(token, scope='drive.file'), token,
                            dict(email='wrong', verified_email=True), token,
                            dict(email=api.OWNER, verified_email=True)]
        for _ in range(2):
            with self.assertRaises(PermissionError):
                api.exchange({})
        self.assertEqual(api.exchange({})[1]['Authorization'], 'Bearer fixture')

    def test_private_atomic_token_and_no_implicit_primary(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory(dir='.') as directory, patch.dict(os.environ, HOME=directory, clear=True):
            path = Path(directory) / 'token.json'
            api.save(path, dict(refresh_token='fixture', dedicated=None))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with patch.object(api, 'paths', return_value=({}, path)):
                with self.assertRaises(ValueError):
                    api.connect()
                os.environ['GOOGLE_CALENDAR_ID'] = 'primary'
                self.assertFalse(api.connect().dedicated)
                del os.environ['GOOGLE_CALENDAR_ID']
                api.save(path, dict(refresh_token='fixture', dedicated='john'))
                self.assertEqual(api.connect().calendar, 'john')

    @patch.object(api, 'google_request')
    def test_incomplete_pagination_and_nonowner_fail_closed(self, http):
        client = api.CalendarAPI('dedicated', {})
        http.side_effect = [dict(accessRole='owner', nextPageToken='more'), TimeoutError('private'),
                            dict(accessRole='writer', nextSyncToken='bad')]
        with self.assertRaises(api.CalendarError) as error:
            client.changes(None)
        self.assertNotIn('private', str(error.exception))
        with self.assertRaises(PermissionError):
            client.changes(None)
