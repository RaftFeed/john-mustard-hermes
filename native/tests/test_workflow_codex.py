import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins'))

from john.workflow_verify import progress


class WorkflowCodexProgressTests(unittest.TestCase):
    def test_progress_tracks_codex_jsonl_thread_and_items(self):
        events = '\n'.join([
            json.dumps({'type': 'thread.started', 'thread_id': 'thr_abc123'}),
            json.dumps({'type': 'turn.started'}),
            json.dumps({'type': 'item.completed', 'item': {'type': 'command_execution', 'command': 'npm test', 'status': 'completed'}}),
            json.dumps({'type': 'item.completed', 'item': {'type': 'file_change', 'changes': [{'path': 'a.js'}], 'status': 'completed'}}),
            json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'done prose only'}}),
            json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10}}),
            json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 20}}),
        ])
        result = progress(events)
        self.assertEqual(result['session_id'], 'thr_abc123')
        self.assertEqual(result['unique_observations'], 3)

    def test_model_tiers_defaults_to_codex_astra_medium(self):
        tiers = json.loads((Path(__file__).resolve().parents[1] / 'model_tiers.json').read_text())
        wf = tiers['john.workflow']
        self.assertEqual(wf['worker_engine'], 'codex')
        self.assertEqual(wf['worker_codex_model'], 'gpt-6.3-astra')
        self.assertEqual(wf['worker_codex_effort'], 'medium')
        self.assertEqual(wf['worker_agy_model'], 'gemini-helium-high')

    def test_launch_dispatches_codex_with_model_and_effort(self):
        import tempfile
        from unittest.mock import patch
        from john.workflow_supervisor import launch, policy
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / 't_codex1'
            (task / 'worktree').mkdir(parents=True)
            settings = policy(root)
            row = {'task_id': 't_codex1', 'attempt': 1, 'body': 'Fixture instructions',
                   'evidence': '{}', 'steering': '[]'}
            calls = []
            def fake_cmd(argv, **kwargs):
                calls.append(argv)
                if 'get-url' in argv:
                    return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                return ''
            # Exercise launch construction without requiring a personal CLI login.
            (root / '.local/bin').mkdir(parents=True)
            (root / '.local/bin/codex').touch()
            (root / '.codex').mkdir()
            (root / '.codex/auth.json').write_text('{}')
            (root / '.ssh').mkdir()
            (root / '.ssh/john-native-github').touch()
            with patch.object(Path, 'home', return_value=root), patch(
                    'john.workflow_supervisor.command', side_effect=fake_cmd):
                unit = launch(root, root, row, settings)
            self.assertEqual(unit, 'john-codex-workflow-t-codex1-1')
            argv = calls[-1]
            self.assertIn('exec', argv)
            self.assertIn('gpt-6.3-astra', argv)
            self.assertIn('model_reasoning_effort=medium', argv)
            self.assertIn('--json', argv)
            self.assertEqual(argv[-1], '-')


if __name__ == '__main__':
    unittest.main()
