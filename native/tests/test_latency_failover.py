"""Real native retry/fallback against local SSE fixtures; no provider tokens/tools."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import model_latency


@unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'requires pinned Hermes')
class LatencyFailoverTests(unittest.TestCase):
    def test_stalled_stream_falls_back_and_new_agent_skips_cooled_model(self):
        from run_agent import AIAgent
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                model = data.get('model')
                if not model:
                    self.send_response(404)  # optional metadata/tokenizer probe
                    self.end_headers()
                    return
                requests.append(model)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                try:
                    if model == 'fixture-stalled':
                        for _ in range(100):
                            self.wfile.write(b': ping\n\n')
                            self.wfile.flush()
                            time.sleep(.05)
                    else:
                        for content, finish in [('LATENCY_OK', None), ('', 'stop')]:
                            packet = {'id': 'fixture', 'object': 'chat.completion.chunk', 'created': 0,
                                      'model': model, 'choices': [{'index': 0, 'delta': {'content': content},
                                                                  'finish_reason': finish}]}
                            self.wfile.write(('data: '+json.dumps(packet)+'\n\n').encode())
                        self.wfile.write(b'data: [DONE]\n\n')
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f'http://127.0.0.1:{server.server_port}/v1'
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(
                    model_latency, 'managed', lambda agent: str(agent.base_url).rstrip('/') == base), \
                    patch('agent.turn_api_error.compute_error_backoff', return_value=0):  # Real retries, no real wait.
                state, uninstall = model_latency.install_latency_policy(Path(tmp)/'state.db', silence_seconds=.4)
                try:
                    for sample in range(2):
                        agent = AIAgent(
                            model='fixture-stalled', provider='custom', base_url=base,
                            api_mode='chat_completions', api_key='fixture-not-a-secret',
                            fallback_model=[{'provider': 'custom', 'model': 'fixture-healthy',
                                             'base_url': base, 'api_mode': 'chat_completions',
                                             'api_key': 'fixture-not-a-secret'}],
                            enabled_toolsets=[], max_iterations=2, max_tokens=32, quiet_mode=True,
                            skip_context_files=True, skip_memory=True, skip_background_review=True,
                            platform='verification', session_id=f'latency-fixture-{sample}', run_budget_seconds=20)
                        agent._persist_disabled = True
                        result = agent.run_conversation('Reply LATENCY_OK; no tools.')
                        self.assertIn('LATENCY_OK', result.get('final_response', ''))
                        self.assertEqual(agent.model, 'fixture-healthy')
                    self.assertEqual(requests.count('fixture-stalled'), 1)
                    self.assertEqual(requests.count('fixture-healthy'), 2)
                    self.assertGreater(state.remaining(type('Model', (), {
                        'base_url': base, 'model': 'fixture-stalled'})()), 0)
                finally:
                    uninstall()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
