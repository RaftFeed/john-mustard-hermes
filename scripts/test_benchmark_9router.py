import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('benchmark', Path(__file__).with_name('benchmark-9router.py'))
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class BenchmarkTests(unittest.TestCase):
    def probe(self, events):
        response = io.BytesIO(('\n'.join('data: ' + json.dumps(row) for row in events) + '\ndata: [DONE]\n').encode())
        response.headers = {'Content-Type': 'text/event-stream'}
        response.status = 200
        with patch.object(benchmark.urllib.request, 'urlopen', return_value=response):
            return benchmark.probe('http://localhost', 'fixture-secret', 'fixture/model', 10, 1)

    def test_visible_content_controls_ttft_not_reasoning_or_role_events(self):
        row = self.probe([{'choices': [{'delta': {'role': 'assistant', 'reasoning_content': 'hidden'}}]},
                          {'model': 'effective', 'choices': [{'delta': {'content': 'Hello'}}]},
                          {'choices': [{'delta': {}, 'finish_reason': 'stop'}]}])
        self.assertEqual(row['status'], 'ok')
        self.assertEqual(row['chars'], 5)
        self.assertIsNotNone(row['ttft_s'])
        self.assertEqual(row['effective_model'], 'effective')
        self.assertNotIn('fixture-secret', json.dumps(row))

    def test_empty_and_truncated_answers_are_not_counted_as_ok(self):
        self.assertEqual(self.probe([{'choices': [{'delta': {}, 'finish_reason': 'stop'}]}])['status'], 'error')
        self.assertEqual(self.probe([{'choices': [{'delta': {'content': 'partial'}, 'finish_reason': 'length'}]}])['status'], 'truncated')

    def test_error_redaction(self):
        error = benchmark.safe_error('account@example.com Bearer abc-secret sk-secret123')
        self.assertNotIn('account@example.com', error)
        self.assertNotIn('abc-secret', error)
        self.assertNotIn('secret123', error)


if __name__ == '__main__':
    unittest.main()
