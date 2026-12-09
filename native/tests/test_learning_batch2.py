"""Owner learning waits for transcript context; URL notes retain safe topic context."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class ContextualLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'knowledge'
        self.now = datetime(2026, 12, 9, 23, 50, tzinfo=timezone(timedelta(hours=7)))

    def event(self, text):
        return SimpleNamespace(text=text, source=SimpleNamespace(user_id='628111'))

    def test_deferred_owner_hook_writes_only_url_with_topic(self):
        from john.learning import apply_hook
        paths = apply_hook(self.event('bukan gitu, panggil aku Rafid; nanti gw kirim laporan. '
                                     'Ini dokumentasi sensor https://example.org/sensor?token=secret#part'),
                           enabled=True, knowledge_root=self.root, allow_commitments=True,
                           defer_stateful=True, now=self.now)
        self.assertEqual([p.parent.name for p in paths], ['world'])
        self.assertFalse((self.root / 'commitments.json').exists())
        note = paths[0].read_text(encoding='utf-8')
        self.assertIn('dokumentasi sensor', note)
        self.assertIn('https://example.org/sensor', note)
        self.assertNotIn('token=secret', note)
        self.assertNotIn('#part', note)

    def test_world_excerpt_strips_other_url_credentials_and_bounds_context(self):
        from john.learning import apply_hook
        text = ('Sensor penelitian: password=very-private api_key=private-secret '
                'https://user:password@example.org/sensor?code=OTP987#secret '
                'dan https://other.example/path?token=other-secret#piece ' + 'b' * 700)
        paths = apply_hook(self.event(text), enabled=True, knowledge_root=self.root,
                           defer_stateful=True, now=self.now)
        self.assertEqual(len(paths), 2)
        note = paths[0].read_text(encoding='utf-8')
        self.assertIn('Sensor penelitian', note)
        self.assertIn('https://example.org/sensor', note)
        for secret in ('user:password', 'very-private', 'private-secret', 'OTP987', 'other-secret', '#piece'):
            self.assertNotIn(secret, note)
        self.assertLess(len(note), 450)

    def test_nightly_learning_requires_user_evidence_and_substantive_request(self):
        from john.learning import apply_nightly_learning
        turns = [
            {'role': 'assistant', 'text': 'jangan pakai tabel markdown'},
            {'role': 'user', 'text': 'bukan gitu'},
            {'role': 'user', 'text': 'jangan pakai tabel markdown di WhatsApp'},
            {'role': 'user', 'text': 'panggil aku Lord Rafid dan jawab singkat aja'},
            {'role': 'user', 'text': 'rekening saya 123456'},
        ]
        extracted = {
            'new_corrections': [
                {'source_turn': 0, 'note': 'ASSISTANT ASSERTION'},
                {'source_turn': 1, 'note': 'CONTEXTLESS'},
                {'source_turn': 2, 'note': 'Gunakan daftar teks, hindari tabel markdown di WhatsApp'},
                {'source_turn': 99, 'note': 'BAD INDEX'},
                {'source_turn': True, 'note': 'BOOL INDEX'},
                {'source_turn': 4, 'note': 'rekening 123456'},
            ],
            'new_preferences': [{'source_turn': 3, 'note': 'Sapa Lord Rafid, jawaban ringkas'}],
        }
        paths = apply_nightly_learning(turns, extracted, knowledge_root=self.root, now=self.now)
        self.assertEqual({p.parent.name for p in paths}, {'learned', 'preferences'})
        correction = (self.root / 'learned' / 'rafid_corrections.md').read_text(encoding='utf-8')
        self.assertIn('hindari tabel markdown', correction)
        for invalid in ('ASSISTANT', 'CONTEXTLESS', 'BAD INDEX', 'BOOL INDEX', 'rekening'):
            self.assertNotIn(invalid, correction)
        self.assertFalse((self.root / 'people').exists())
        self.assertFalse((self.root / 'facts').exists())

    def test_nightly_commitments_use_actual_source_and_reject_ordinary_future_chat(self):
        from john.evolution import list_commitments
        from john.learning import apply_nightly_learning
        turns = [{'role': 'user', 'text': 'besok gw makan nasi'},
                 {'role': 'user', 'text': 'nanti gw kirim laporan ke Budi'},
                 {'role': 'assistant', 'text': 'nanti gw kirim laporan ke Budi'}]
        extracted = {'new_commitments': [
            {'source_turn': 0, 'note': 'Janji makan nasi'},
            {'source_turn': 1, 'note': 'MODEL INVENTED JANJI'},
            {'source_turn': 2, 'note': 'ASSISTANT JANJI'},
        ]}
        apply_nightly_learning(turns, extracted, knowledge_root=self.root, now=self.now)
        commitments = list_commitments(self.root, status='open')
        self.assertEqual([item['text'] for item in commitments], ['nanti gw kirim laporan ke Budi'])

    def test_nightly_learning_is_idempotent_and_bounds_model_notes(self):
        from john.learning import apply_nightly_learning
        turns = [{'role': 'user', 'text': 'jangan pakai bahasa formal di WhatsApp'}]
        extracted = {'new_corrections': [{'source_turn': 0, 'note': 'Santai ' + 'x' * 600}]}
        apply_nightly_learning(turns, extracted, knowledge_root=self.root, now=self.now)
        apply_nightly_learning(turns, extracted, knowledge_root=self.root, now=self.now)
        lines = (self.root / 'learned' / 'rafid_corrections.md').read_text(encoding='utf-8').splitlines()
        bullets = [line for line in lines if line.startswith('- [')]
        self.assertEqual(len(bullets), 1)
        self.assertLessEqual(len(bullets[0].split('] ', 1)[1]), 400)

    def test_nightly_learning_rejects_malformed_types_and_empty_intents(self):
        from john.learning import apply_nightly_learning
        turns = [{'role': 'user', 'text': 'panggil aku'}]
        extracted = {'new_corrections': 'not a list',
                     'new_preferences': [None, {'source_turn': -1, 'note': 'invalid'},
                                         {'source_turn': 0, 'note': {'bad': 'data'}},
                                         {'source_turn': 0, 'note': 'Invented name'}]}
        self.assertEqual(apply_nightly_learning(turns, extracted, knowledge_root=self.root), [])
        self.assertFalse(self.root.exists())

    def test_nightly_learning_does_not_turn_questions_into_invented_preferences(self):
        from john.learning import apply_nightly_learning
        texts = ['panggil aku apa?', 'panggil aku apa',
                 'apakah aku pernah bilang singkat aja', 'kenapa jangan pakai tabel markdown']
        for text in texts:
            with self.subTest(text=text):
                turns = [{'role': 'user', 'text': text}]
                extracted = {
                    'new_preferences': [{'source_turn': 0, 'note': 'Panggil owner Pak Boss'}],
                    'new_corrections': [{'source_turn': 0, 'note': 'Jangan gunakan tabel markdown'}],
                }
                self.assertEqual(apply_nightly_learning(turns, extracted, knowledge_root=self.root), [])
        self.assertFalse(self.root.exists())


if __name__ == '__main__':
    unittest.main()
