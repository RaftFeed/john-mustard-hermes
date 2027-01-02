from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import secret_guard


class EndpointTests(unittest.TestCase):
    def test_complete_endpoint_only(self):
        endpoint = 'https://oauth2.googleapis.com/token'

        def assignment(value):
            return 'TOK' + 'EN = ' + repr(value)

        self.assertEqual(secret_guard.scan_text(assignment(endpoint)), [])
        for value in ('Z' * 25, 'https://' + 'user:pass@example.org/token',
                      'https://example.org/token?sig=123', endpoint + '#key',
                      endpoint + '/' + 'a' * 30, endpoint + '/private', 'https://[broken'):
            with self.subTest(value=value):
                self.assertTrue(secret_guard.scan_text(assignment(value)))
        mixed = assignment(endpoint) + ', ' + assignment('Z' * 25)
        self.assertTrue(secret_guard.scan_text(mixed))
        kinds = secret_guard.scan_text(assignment(endpoint + '/ghp_' + 'a' * 24))
        self.assertIn('github_token', [item['kind'] for item in kinds])
