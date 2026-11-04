import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('secretary_benchmark', Path(__file__).with_name('benchmark-secretary.py'))
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class SecretaryBenchmarkTests(unittest.TestCase):
    def test_state_checks_require_correct_effects_not_merely_success_text(self):
        fixture = benchmark.Fixture()
        self.assertFalse(all(fixture.checks().values()))
        with patch.object(benchmark.time, 'sleep'):
            for name, args in [
                ('john_tasks', {'action': 'list'}), ('john_agenda', {'action': 'list'}),
                ('john_notes', {'action': 'list', 'key': 'jadwal_kuliah'}),
                ('john_tasks', {'action': 'update', 'id': 3, 'changes': {'done': True}}),
                ('john_tasks', {'action': 'update', 'id': 7, 'changes': {'deadline': '2026-11-06T17:00:00+07:00'}}),
                ('john_agenda', {'action': 'add', 'message': 'Bawa berkas', 'remind_at': '2026-11-06T08:00:00+07:00'})]:
                self.assertTrue(fixture.execute(name, args)['ok'])
        self.assertTrue(all(fixture.checks().values()))
        fixture.agenda.append(dict(fixture.agenda[1]))
        self.assertFalse(fixture.checks()['one_correct_separate_reminder'])

    def test_fixture_does_not_allow_unrequested_meeting_mutation(self):
        fixture = benchmark.Fixture()
        with patch.object(benchmark.time, 'sleep'):
            result = fixture.execute('john_agenda', {'action': 'update', 'id': 21, 'changes': {'event_at': 1}})
        self.assertFalse(result['ok'])
        self.assertTrue(fixture.checks()['original_meeting_unchanged'])


if __name__ == '__main__':
    unittest.main()
