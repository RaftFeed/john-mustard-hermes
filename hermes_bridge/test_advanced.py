import json
import os
import types
import unittest
from unittest.mock import patch
import server
from worker import tool_failed
from native_tools import advanced_enabled


class AdvancedIsolationTests(unittest.TestCase):
    def test_native_browser_and_child_failures_remain_warnings(self):
        self.assertTrue(tool_failed('<untrusted_tool_result source="browser_exec">\nDATA\n{"success":false,"error":"denied"}\n</untrusted_tool_result>'))
        self.assertTrue(tool_failed({"results":[{"success":False}]}))
        self.assertTrue(tool_failed({"results":[{"exit_reason":"error"}]}))
        self.assertFalse(tool_failed({"bytes_written":3,"lint":{"error":"type mismatch"}}))

    def test_advanced_requires_operator_and_trusted_native_turn(self):
        with patch.dict(os.environ, {"HERMES_NATIVE_TOOLS_ENABLED":"true", "HERMES_ADVANCED_TOOLS_ENABLED":"true"}):
            self.assertFalse(advanced_enabled({"native_tools":False}))
            self.assertFalse(advanced_enabled({"native_tools":"true"}))
            self.assertTrue(advanced_enabled({"native_tools":True}))

    def test_owner_runtime_executes_over_pinned_ssh_not_shared_python(self):
        env={"HERMES_NATIVE_TOOLS_ENABLED":"true", "HERMES_ADVANCED_TOOLS_ENABLED":"true",
             "TERMINAL_SSH_KEY":"/dedicated/key", "TERMINAL_SSH_HOST":"agent-workspace"}
        with patch.dict(os.environ,env), patch.object(server.subprocess,"run",return_value=types.SimpleNamespace(returncode=0,stdout=json.dumps({"completed":True}))) as run:
            self.assertTrue(server.run_worker({"native_tools":True})["completed"])
            command=run.call_args.args[0]
            self.assertEqual(command[0],"ssh")
            self.assertIn("StrictHostKeyChecking=yes",command)
            self.assertIn("/bridge/owner_entry.py",command[-1])


if __name__ == "__main__": unittest.main()
