"""Run inside hermes-chat after provisioning the SSH sandbox; no real LLM or WhatsApp traffic."""
import json
import shutil
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, "/bridge")
import server as bridge

suffix = uuid.uuid4().hex[:10]
skill_name = "john-smoke-" + suffix
project = "/workspace/.john-agent-smoke-" + suffix
skill_content = f"---\nname: {skill_name}\ndescription: Native runtime verification fixture.\n---\n\nUse only for this smoke test.\n"
actions = [
    ("write_file", {"path": project + "/add.cjs", "content": "module.exports = (a,b) => a+b;\n"}),
    ("terminal", {"command": f"cd {project} && node -e \"require('node:assert/strict').equal(require('./add.cjs')(2,3),5);console.log('NATIVE_TESTS_OK')\" && git init -q && git add add.cjs && git -c user.name=John -c user.email=john@localhost commit -qm 'Verify native coding tools' && git status --short"}),
    ("skill_manage", {"operations": [{"action": "create", "name": skill_name, "content": skill_content}]}),
]
observed = []


class MockProvider(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.send_response(405); self.end_headers()

    def do_DELETE(self):
        self.send_response(200); self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        if self.path.endswith("chat/completions"):
            index = len(observed)
            observed.append(body)
            if index < len(actions):
                name, args = actions[index]
                delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": "smoke_" + str(index),
                    "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
                finish = "tool_calls"
            else:
                delta = {"role": "assistant", "content": "native-smoke-ok"}; finish = "stop"
            chunk = {"id": "smoke", "object": "chat.completion.chunk", "created": 0, "model": "smoke"}
            first = {**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
            last = {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
            data = ("data: " + json.dumps(first) + "\n\ndata: " + json.dumps(last) + "\n\ndata: [DONE]\n\n").encode()
            content_type = "text/event-stream"
        else:
            method = body.get("method", "")
            if method.startswith("notifications/"):
                self.send_response(202); self.end_headers(); return
            value = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "smoke", "version": "1"}} if method == "initialize" else {"tools": []} if method == "tools/list" else {}
            data = json.dumps({"jsonrpc": "2.0", "id": body.get("id"), "result": value}).encode()
            content_type = "application/json"
        self.send_response(200); self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)


httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockProvider)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
payload = {"native_tools": True, "callback_url": "http://127.0.0.1:" + str(httpd.server_port), "turn_token": "a" * 64,
           "system_prompt": "Execute the requested workspace verification tools.",
           "messages": [{"role": "user", "content": "Verify the isolated coding workspace."}], "timeout_seconds": 180}
try:
    result = bridge.run_worker(payload)
    details = result.get("external_tools", [])
    assert result.get("completed") and result.get("final_response") == "native-smoke-ok", result.get("error_code")
    assert len(details) == 3 and all(t["success"] for t in details), details
    assert "NATIVE_TESTS_OK" in json.dumps(observed[-1]["messages"]), "Node test did not execute"
    assert Path("/skills", skill_name, "SKILL.md").is_file(), "Skill did not persist"
    # A second worker must discover and read the skill created by the first.
    actions[:] = [("skill_view", {"name": skill_name}), ("read_file", {"path": project + "/add.cjs"}),
                  ("terminal", {"command": "rm -rf -- " + project})]
    observed.clear()
    repeated = bridge.run_worker(payload)
    repeated_tools = repeated.get("external_tools", [])
    assert repeated.get("completed") and len(repeated_tools) == len(actions) and all(t["success"] for t in repeated_tools), repeated.get("error_code")
    print(json.dumps({"native_coding": "passed", "node_test": "passed", "git_commit": "passed", "skill_persistence": "passed", "workspace": project}))
finally:
    httpd.shutdown(); httpd.server_close()
    target = Path("/skills", skill_name)
    if target.is_dir() and target.parent == Path("/skills"):
        shutil.rmtree(target)
