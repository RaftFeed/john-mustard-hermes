"""Run inside hermes-chat after provisioning the SSH sandbox; no real LLM or WhatsApp traffic."""
import json
import os
import shutil
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, "/bridge")
import server as bridge

suffix = uuid.uuid4().hex[:10]
advanced = os.environ.get("HERMES_ADVANCED_TOOLS_ENABLED") == "true"
memory_marker = "John smoke fixture " + suffix
skill_name = "john-smoke-" + suffix
project = "/workspace/.john-agent-smoke-" + suffix
skill_content = f"---\nname: {skill_name}\ndescription: Native runtime verification fixture.\n---\n\nUse only for this smoke test.\n"
actions = [
    ("write_file", {"path": project + "/add.cjs", "content": "module.exports = (a,b) => a+b;\n"}),
    ("terminal", {"command": f"cd {project} && node -e \"require('node:assert/strict').equal(require('./add.cjs')(2,3),5);console.log('NATIVE_TESTS_OK')\" && git init -q && git add add.cjs && git -c user.name=John -c user.email=john@localhost commit -qm 'Verify native coding tools' && git status --short"}),
    ("skill_manage", {"operations": [{"action": "create", "name": skill_name, "content": skill_content}]}),
]
if advanced: actions.append(("memory", {"action":"add", "target":"memory", "content":memory_marker}))
observed = []
hold_provider = None
provider_entered = threading.Event()
memory_cleaned = False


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
            if not body.get("tools") or any(m.get("role") == "system" and "You name chat sessions" in str(m.get("content", "")) for m in body.get("messages", [])):
                data = json.dumps({"id":"title", "object":"chat.completion", "model":"smoke", "choices":[{"index":0,"message":{"role":"assistant","content":"{\"title\":\"Native runtime smoke\"}"},"finish_reason":"stop"}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
            if hold_provider is not None:
                provider_entered.set()
                hold_provider.wait(15)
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
        self.send_header("Content-Length", str(len(data))); self.end_headers()
        try: self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError): pass


httpd = ThreadingHTTPServer(("0.0.0.0" if advanced else "127.0.0.1", 0), MockProvider)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
payload = {"native_tools": True, "session_key": uuid.uuid4().hex, "callback_url": "http://" + ("hermes-chat" if advanced else "127.0.0.1") + ":" + str(httpd.server_port), "turn_token": uuid.uuid4().hex + uuid.uuid4().hex,
           "system_prompt": "Execute the requested workspace verification tools.",
           "messages": [{"role": "user", "content": "Verify the isolated coding workspace."}], "timeout_seconds": 180}
try:
    result = bridge.run_worker(payload)
    details = result.get("external_tools", [])
    assert result.get("completed") and result.get("final_response") == "native-smoke-ok", result.get("error_code")
    assert len(details) == len(actions) and all(t["success"] for t in details), details
    assert "NATIVE_TESTS_OK" in json.dumps(observed[-1]["messages"]), "Node test did not execute"
    assert Path("/skills", skill_name, "SKILL.md").is_file(), "Skill did not persist"
    # A second worker must discover and read the skill created by the first.
    actions[:] = [("skill_view", {"name": skill_name}), ("read_file", {"path": project + "/add.cjs"}),
                  ("terminal", {"command": "rm -rf -- " + project})]
    observed.clear()
    repeated = bridge.run_worker(payload)
    repeated_tools = repeated.get("external_tools", [])
    assert repeated.get("completed") and len(repeated_tools) == len(actions) and all(t["success"] for t in repeated_tools), repeated.get("error_code")
    if advanced:
        assert sum(m.get("role") == "user" for m in observed[0]["messages"]) >= 2, "Session history did not resume"
        # Resumed sessions retain their frozen prompt snapshot for cache reuse;
        # a fresh session must load the updated persistent owner memory.
        original_session = payload["session_key"]
        payload["session_key"] = uuid.uuid4().hex
        actions.clear(); observed.clear()
        assert bridge.run_worker(payload).get("completed")
        assert memory_marker in observed[0]["messages"][0]["content"], "Owner memory did not cross session boundary"
        payload["session_key"] = original_session
        checkpoint_code = f"""
from pathlib import Path
from tools.checkpoint_manager import CheckpointManager
p=Path({project!r});p.mkdir(exist_ok=True)
f=p/'restore.txt';f.write_text('before')
m=CheckpointManager(enabled=True);m.new_turn()
assert m.ensure_checkpoint(str(p)), 'Checkpoint creation failed'
snapshot=m.list_checkpoints(str(p))[0]['hash']
f.write_text('after');m.record_agent_write(str(f))
assert m.restore(str(p),snapshot,safe=True)['success']
assert f.read_text()=='before', 'Safe restore failed'
f.write_text('agent');m.record_agent_write(str(f));f.write_text('user edit')
assert m.restore(str(p),snapshot,safe=True)['success']
assert f.read_text()=='user edit', 'User edit was clobbered'
print('CHECKPOINT_RESTORE_OK')
from agent.curator import run_curator_review
assert run_curator_review(synchronous=True,dry_run=True,consolidate=False) is not None
print('CURATOR_REVIEW_OK')
"""
        import shlex
        actions[:] = [
            ("browser_exec", {"code": "# Verify sandbox browser\nnew_tab('data:text/html,<title>John Browser Smoke</title><p>ok</p>')\nprint(js('document.title'))\ncapture_screenshot()", "timeout_s": 40}),
            ("session_search", {"query": "Verify isolated coding workspace"}),
            ("terminal", {"command": "python -c " + shlex.quote(checkpoint_code) + " && printf 'x: int = 2.5\\n' > " + project + "/bad.py && python /bridge/workspace_admin.py diagnostics --project " + project}),
        ]
        observed.clear()
        checked = bridge.run_worker(payload)
        assert checked.get("completed") and all(t["success"] for t in checked.get("external_tools", [])), (checked.get("error_code"), checked.get("external_tools"))
        results = json.dumps(observed[-1]["messages"])
        assert "John Browser Smoke" in results, "Browser failed"
        assert "CHECKPOINT_RESTORE_OK" in results, "Checkpoint restore failed"
        assert "CURATOR_REVIEW_OK" in results, "Curator review failed"
        assert "diagnostics" in results and "pyright" in results, "Language server diagnostics missing"
        actions[:] = [("delegate_task", {"tasks": [{"goal": "Reply native-smoke-ok. Do not use tools."}]})]
        observed.clear()
        delegated = bridge.run_worker(payload)
        assert delegated.get("completed") and any(t["name"] == "delegate_task" and t["success"] for t in delegated.get("external_tools", [])), delegated.get("error_code")
        assert len(observed) >= 3, "Child did not use scoped provider"
        delegate_outputs = [m.get("content", "") for body in observed for m in body["messages"] if m.get("role") == "tool"]
        assert not any('"mode": "background"' in str(output) and '"status": "dispatched"' in str(output) for output in delegate_outputs), "Child did not join the parent turn"
        actions[:] = [("terminal", {"command": "rm -rf -- " + project}),
                      ("memory", {"action":"remove", "target":"memory", "old_text":memory_marker})]
        observed.clear()
        cleaned = bridge.run_worker(payload)
        assert cleaned.get("completed") and all(t["success"] for t in cleaned.get("external_tools", []))
        memory_cleaned = True
        actions.clear(); observed.clear()
        hold_provider = threading.Event()
        cancelled = {}
        thread = threading.Thread(target=lambda: cancelled.update(bridge.run_worker(payload)), daemon=True)
        thread.start()
        assert provider_entered.wait(20), "Cancellation fixture did not start"
        bridge.cancel_owner(payload["turn_token"])
        thread.join(15)
        hold_provider.set()
        assert not thread.is_alive() and cancelled.get("failed"), "Owner worker did not cancel"
    summary = {"native_coding": "passed", "node_test": "passed", "git_commit": "passed", "skill_persistence": "passed", "workspace": project}
    if advanced:
        summary.update({name:"passed" for name in ["session_resume", "owner_memory", "browser", "checkpoint_restore", "user_edit_preservation", "diagnostics", "curator", "delegation", "cancellation"]})
    print(json.dumps(summary))
finally:
    if advanced and not memory_cleaned:
        actions[:] = [("memory", {"action":"remove", "target":"memory", "old_text":memory_marker})]
        observed.clear()
        bridge.run_worker(payload)
    httpd.shutdown(); httpd.server_close()
    target = Path("/skills", skill_name)
    if target.is_dir() and target.parent == Path("/skills"):
        shutil.rmtree(target)
