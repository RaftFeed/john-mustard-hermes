import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import threading
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


server = load("john_bridge_server", "server.py")
worker = load("john_bridge_worker", "worker.py")


class BridgeTests(unittest.TestCase):
    def test_native_response_sends_headers_before_work_finishes(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True); thread.start()
        release, started = threading.Event(), threading.Event()

        def execute(_payload):
            started.set(); release.wait(5)
            return {"completed": True, "final_response": "ok"}

        try:
            with patch.dict(os.environ, {"HERMES_CHAT_KEY": "test-key", "JOHN_CALLBACK_URL": "http://john:4500", "HERMES_NATIVE_TOOLS_ENABLED": "true"}), \
                    patch.object(server, "run_worker", execute):
                payload = {"native_tools": True, "callback_url": "http://john:4500", "turn_token": "a" * 64, "messages": [{}]}
                request = urllib.request.Request("http://127.0.0.1:%d/turn" % httpd.server_port, data=json.dumps(payload).encode(), headers={"Authorization": "Bearer test-key"})
                with urllib.request.urlopen(request, timeout=2) as response:
                    self.assertTrue(started.wait(1))
                    self.assertFalse(release.is_set())
                    release.set()
                    self.assertTrue(json.load(response)["completed"])
        finally:
            release.set(); httpd.shutdown(); httpd.server_close(); thread.join()

    def test_owner_workspace_config_is_temporary_and_uses_only_sandbox_ssh(self):
        with tempfile.TemporaryDirectory() as skills:
            seen = {}

            def start(args, **kwargs):
                env = kwargs["env"]
                home = Path(env["HERMES_HOME"])
                config = json.loads((home / "config.yaml").read_text())
                seen.update(env=env, home=home)
                self.assertEqual(config["terminal"]["backend"], "ssh")
                self.assertEqual(config["terminal"]["env_passthrough"], [])
                self.assertFalse(config["memory"]["memory_enabled"])
                self.assertEqual((home / "skills").resolve(), Path(skills).resolve())
                self.assertNotIn("OPENAI_API_KEY", env)
                self.assertNotIn("HERMES_CHAT_KEY", env)
                self.assertEqual(env["TERMINAL_SSH_HOST"], "sandbox")
                self.assertEqual(env["TERMINAL_ENV"], "ssh")
                self.assertNotIn("TERMINAL_ENV_PASSTHROUGH", env)
                Path(args[-1]).write_text(json.dumps({"completed": True}))
                return types.SimpleNamespace(returncode=0, communicate=lambda *_a, **_k: None)

            with patch.dict(os.environ, {"HERMES_NATIVE_TOOLS_ENABLED": "true", "HERMES_AGENT_SKILLS_DIR": skills,
                                        "TERMINAL_SSH_HOST": "sandbox", "TERMINAL_SSH_KEY": "/sandbox-only-key",
                                        "TERMINAL_ENV_PASSTHROUGH": "OPENAI_API_KEY", "OPENAI_API_KEY": "secret"}), \
                    patch.object(server.subprocess, "Popen", start):
                result = server.run_worker({"native_tools": True, "callback_url": "http://john:4500", "turn_token": "a" * 64})
            self.assertTrue(result["completed"])
            self.assertFalse(seen["home"].exists())

    def test_native_tool_allowlist_needs_both_operator_and_trusted_turn(self):
        for enabled, requested in [(False, True), (True, False), (True, True)]:
            seen = {}

            class Agent:
                def __init__(self, **kwargs):
                    seen.update(kwargs)
                    self.tools = [{"function": {"name": n}} for n in ["terminal", "write_file", "skill_manage", "shell", "memory", "delegate_task", "mcp__john__addTodo"]]

                def run_conversation(self, **kwargs):
                    seen["tools"] = [t["function"]["name"] for t in self.tools]
                    return {"completed": True, "final_response": "ok"}

            native = types.ModuleType("run_agent"); native.AIAgent = Agent
            discovery = types.ModuleType("tools.mcp_tool_discovery"); discovery.discover_mcp_tools = lambda: None
            with patch.dict(os.environ, {"HERMES_NATIVE_TOOLS_ENABLED": "true" if enabled else "false"}), \
                    patch.dict(sys.modules, {"run_agent": native, "tools.mcp_tool_discovery": discovery}):
                worker.run({"native_tools": requested, "callback_url": "http://john:4500", "turn_token": "a" * 64,
                            "system_prompt": "safe", "messages": [{"role": "user", "content": "test"}]})
            expected = ["terminal", "write_file", "skill_manage", "mcp__john__addTodo"] if enabled and requested else ["mcp__john__addTodo"]
            self.assertEqual(seen["tools"], expected)
            self.assertEqual(seen["max_iterations"], 20 if enabled and requested else 5)

    def test_http_authorization_and_callback_are_bound_to_operator_configuration(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        url = "http://127.0.0.1:%d/turn" % httpd.server_address[1]
        payload = {"callback_url": "http://john:4500", "turn_token": "a" * 64,
                   "messages": [{"role": "user", "content": "test"}]}

        def send(key, body):
            req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                         headers={"Authorization": "Bearer " + key})
            return urllib.request.urlopen(req)

        try:
            with patch.dict(os.environ, {"HERMES_CHAT_KEY": "test-key", "JOHN_CALLBACK_URL": "http://john:4500"}), \
                    patch.object(server, "run_worker", return_value={"completed": True}) as execute:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    send("wrong-key", payload)
                self.assertEqual(error.exception.code, 401)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    send("test-key", {**payload, "callback_url": "http://other-user"})
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(execute.call_count, 0)
                with send("test-key", payload) as response:
                    self.assertTrue(json.load(response)["completed"])
                self.assertEqual(execute.call_count, 1)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join()

    def test_worker_process_gets_private_home_and_only_turn_authority(self):
        homes = []
        payload = {"callback_url": "http://john:4500", "turn_token": "a" * 64, "timeout_seconds": 5}

        def subprocess_popen(args, **kwargs):
            env = kwargs["env"]
            home = Path(env["HERMES_HOME"])
            homes.append(home)
            self.assertNotIn("HERMES_CHAT_KEY", env)
            self.assertNotIn("OPENAI_API_KEY", env)
            config = json.loads((home / "config.yaml").read_text())
            self.assertEqual(config["mcp_servers"]["john"]["headers"]["Authorization"], "Bearer " + "a" * 64)
            self.assertEqual(config["tools"]["tool_search"]["enabled"], "off")
            Path(args[-1]).write_text(json.dumps({"completed": True, "final_response": "ok"}))
            return types.SimpleNamespace(returncode=0, communicate=lambda *_args, **_kwargs: None)

        with patch.dict(os.environ, {"HERMES_CHAT_KEY": "bridge-secret", "OPENAI_API_KEY": "provider-secret"}), \
                patch.object(server.subprocess, "Popen", subprocess_popen):
            self.assertTrue(server.run_worker(payload)["completed"])
            self.assertTrue(server.run_worker(payload)["completed"])
        self.assertNotEqual(homes[0], homes[1])
        self.assertTrue(all(not home.exists() for home in homes))

    def test_worker_timeout_does_not_retry(self):
        proc = unittest.mock.Mock(pid=123)
        proc.communicate.side_effect = [server.subprocess.TimeoutExpired("worker", 1), None]
        with patch.object(server.subprocess, "Popen", return_value=proc) as start, \
                patch.object(server.subprocess, "run") as kill_tree, \
                patch.object(server.os, "killpg", create=True) as kill_group:
            result = server.run_worker({"callback_url": "http://john:4500", "turn_token": "a" * 64})
            if os.name == "nt":
                self.assertEqual(kill_tree.call_args.args[0], ["taskkill", "/PID", "123", "/T", "/F"])
            else:
                kill_group.assert_called_once_with(123, server.signal.SIGKILL)
        self.assertTrue(result["failed"])
        self.assertFalse(result["completed"])
        self.assertEqual(result["error_code"], "WORKER_TIMEOUT")
        self.assertEqual(start.call_count, 1)

    def test_worker_exit_and_missing_output_have_safe_distinct_codes(self):
        payload = {"callback_url": "http://john:4500", "turn_token": "a" * 64}
        for returncode, expected in [(1, "WORKER_EXIT"), (0, "WORKER_OUTPUT")]:
            proc = types.SimpleNamespace(returncode=returncode, communicate=lambda *_a, **_k: None)
            with patch.object(server.subprocess, "Popen", return_value=proc):
                result = server.run_worker(payload)
            self.assertEqual(result["error_code"], expected)
            self.assertNotIn(payload["turn_token"], json.dumps(result))

    def test_native_agent_contract_preserves_history_and_disables_host_identity(self):
        seen = {}

        class Agent:
            def __init__(self, **kwargs):
                seen.update(kwargs)
                self.tools = [{"function": {"name": "shell"}}, {"function": {"name": "mcp__john__addTodo"}}]

            def run_conversation(self, **kwargs):
                seen["conversation"] = kwargs
                seen["tools"] = self.tools
                return {"completed": True, "failed": False, "final_response": "John"}

        discovery = types.ModuleType("tools.mcp_tool_discovery")
        discovery.discover_mcp_tools = lambda: seen.update(discovered=True)
        native = types.ModuleType("run_agent")
        native.AIAgent = Agent
        with patch.dict(sys.modules, {"run_agent": native, "tools.mcp_tool_discovery": discovery}):
            result = worker.run({"callback_url": "http://john:4500", "turn_token": "a" * 64,
                                 "system_prompt": "John identity", "messages": [
                                     {"role": "assistant", "content": "previous"},
                                     {"role": "user", "content": "current"}]})
        self.assertTrue(result["completed"])
        self.assertTrue(seen["discovered"])
        self.assertEqual(seen["enabled_toolsets"], ["mcp-john"])
        self.assertTrue(seen["skip_context_files"])
        self.assertTrue(seen["skip_memory"])
        self.assertFalse(seen["load_soul_identity"])
        self.assertEqual(seen["conversation"]["user_message"], "current")
        self.assertEqual(seen["conversation"]["conversation_history"], [{"role": "assistant", "content": "previous"}])
        self.assertEqual(seen["tools"], [{"function": {"name": "mcp__john__addTodo"}}])


if __name__ == "__main__":
    unittest.main()
