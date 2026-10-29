"""Private HTTP bridge; Hermes and its dependencies live outside the Node core."""
import hmac
import json
import os
import signal
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from native_tools import native_enabled, advanced_enabled

SLOTS = threading.BoundedSemaphore(4)
OWNER_SLOT = threading.BoundedSemaphore(1)


def cancel_owner(token):
    if os.environ.get("HERMES_ADVANCED_TOOLS_ENABLED") != "true": return
    subprocess.run(["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5",
        "-p", os.environ.get("TERMINAL_SSH_PORT", "2222"), "-i", os.environ["TERMINAL_SSH_KEY"],
        os.environ.get("TERMINAL_SSH_USER", "agent") + "@" + os.environ["TERMINAL_SSH_HOST"],
        "python /bridge/cancel_owner.py " + token], timeout=8, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_worker(payload):
    native = native_enabled(payload)
    timeout = min(598 if native else 88, max(1, float(payload.get("timeout_seconds", 85))))
    if advanced_enabled(payload):
        # Advanced tools execute Python locally: run the entire owner agent in
        # the credential-free workspace, never inside the shared bridge.
        command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                   "-o", "ConnectTimeout=8", "-p", os.environ.get("TERMINAL_SSH_PORT", "2222"),
                   "-i", os.environ["TERMINAL_SSH_KEY"],
                   os.environ.get("TERMINAL_SSH_USER", "agent") + "@" + os.environ["TERMINAL_SSH_HOST"],
                   "timeout -k 5 " + str(int(timeout)) + " python /bridge/owner_entry.py"]
        try:
            result = subprocess.run(command, input=json.dumps(payload), capture_output=True, text=True, timeout=timeout + 6)
            if result.returncode: return {"completed": False, "failed": True, "error_code": "WORKER_EXIT"}
            return json.loads(result.stdout)
        except subprocess.TimeoutExpired:
            return {"completed": False, "failed": True, "error_code": "WORKER_TIMEOUT"}
        except (ValueError, OSError):
            return {"completed": False, "failed": True, "error_code": "WORKER_OUTPUT"}
    with tempfile.TemporaryDirectory(prefix="john-hermes-") as home:
        env = os.environ.copy()
        env["HERMES_HOME"] = home
        # No inherited provider or administrative credentials enter the worker.
        for key in list(env):
            if any(word in key for word in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")) or key in ("HERMES_CHAT_KEY", "NINEROUTER_KEY", "GEMINI_KEYS"):
                del env[key]
            elif key.startswith("TERMINAL_"):
                del env[key]
        # Only the dedicated sandbox SSH connection is available to native tools.
        if native:
            env.update({key: os.environ[key] for key in ("TERMINAL_SSH_HOST", "TERMINAL_SSH_PORT", "TERMINAL_SSH_USER", "TERMINAL_SSH_KEY") if key in os.environ})
            if not env.get("TERMINAL_SSH_HOST") or not env.get("TERMINAL_SSH_KEY"):
                return {"completed": False, "failed": True, "error_code": "WORKSPACE_UNAVAILABLE"}
            env.update(TERMINAL_ENV="ssh", TERMINAL_CWD="/workspace", TERMINAL_TIMEOUT="120", HERMES_SESSION_PLATFORM="api_server")
            skills = Path(os.environ.get("HERMES_AGENT_SKILLS_DIR", "/skills"))
            if not skills.is_dir():
                return {"completed": False, "failed": True, "error_code": "WORKSPACE_UNAVAILABLE"}
            for source in Path(__file__).with_name("bundled_skills").glob("*"):
                target = skills / source.name
                if source.is_dir() and not target.exists():
                    shutil.copytree(source, target)
            Path(home, "skills").symlink_to(skills, target_is_directory=True)
        config = {"tools": {"tool_search": {"enabled": "off"}}, "mcp_servers": {"john": {
            "url": payload["callback_url"].rstrip("/") + "/mcp",
            "headers": {"Authorization": "Bearer " + payload["turn_token"]},
        }}}
        config["memory"] = {"memory_enabled": False, "user_profile_enabled": False}
        if native:
            config["terminal"] = {"backend": "ssh", "cwd": "/workspace", "env_passthrough": []}
            config["skills"] = {"external_dirs": ["/john-skills"]}
            # Only the isolated unprivileged sandbox runs shell commands. No interactive CLI approval loop.
            config["approvals"] = {"mode": "off"}
        for server in payload.get("external_servers", []):
            name = server["name"]
            if name == "john" or not name.replace("_", "").isalnum():
                raise ValueError("Reserved or invalid MCP name")
            config["mcp_servers"][name] = {"url": server["url"], "headers": server.get("headers", {})}
            if server.get("allowedTools") is not None:
                config["mcp_servers"][name]["tools"] = {"include": server["allowedTools"]}
        # JSON is valid YAML; avoid an additional bridge dependency.
        Path(home, "config.yaml").write_text(json.dumps(config), encoding="utf-8")
        result_path = Path(home, "result.json")
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("worker.py")), str(result_path)],
            stdin=subprocess.PIPE, text=True, encoding="utf-8", env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
        try:
            proc.communicate(json.dumps(payload), timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            return {"completed": False, "failed": True, "error_code": "WORKER_TIMEOUT"}
        if proc.returncode:
            return {"completed": False, "failed": True, "error_code": "WORKER_EXIT"}
        try:
            return json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"completed": False, "failed": True, "error_code": "WORKER_OUTPUT"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass  # HTTP logs must not contain turn credentials or chat text.

    def reply(self, status, result):
        data = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def native_reply(self, payload):
        # JSON permits leading whitespace. Flush it periodically so long owner
        # turns do not hit HTTP client's idle/header timeout before our budget.
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Connection", "close")
        self.end_headers()
        done, outcome = threading.Event(), {}

        def execute():
            try:
                outcome.update(run_worker(payload))
            except Exception:
                outcome.update(completed=False, failed=True, error_code="WORKER_EXCEPTION")
            finally:
                done.set()

        threading.Thread(target=execute, daemon=True).start()
        connected = True
        while True:
            if connected:
                try:
                    self.wfile.write(b"\n"); self.wfile.flush()
                except OSError:
                    connected = False
            if done.wait(20):
                break
        if connected:
            try:
                self.wfile.write(json.dumps(outcome).encode())
            except OSError:
                pass

    def do_GET(self):
        self.reply(200 if self.path == "/health" else 404, {"service": "john-hermes-bridge"})

    def do_POST(self):
        key = os.environ.get("HERMES_CHAT_KEY", "")
        auth = self.headers.get("Authorization", "")
        if not key or not hmac.compare_digest(auth.encode(), ("Bearer " + key).encode()):
            return self.reply(401, {"error": "Unauthorized"})
        if self.path not in ("/turn", "/cancel"):
            return self.reply(404, {"error": "Not found"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 2_097_152:
                return self.reply(413, {"error": "Invalid request size"})
            payload = json.loads(self.rfile.read(size))
            if self.path == "/cancel":
                token = payload.get("turn_token", "")
                if len(token) != 64 or any(c not in "0123456789abcdef" for c in token): raise ValueError()
                cancel_owner(token)
                return self.reply(200, {"cancel_requested": True})
            # Callback destination is operator-configured, never chosen by chat content.
            callback = os.environ.get("JOHN_CALLBACK_URL", "")
            if not callback or payload.get("callback_url") != callback:
                return self.reply(400, {"error": "Invalid callback"})
            token = payload.get("turn_token", "")
            if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
                raise ValueError()
            if not isinstance(payload.get("messages"), list) or not payload["messages"]:
                raise ValueError()
            slots = OWNER_SLOT if native_enabled(payload) else SLOTS
            if not slots.acquire(blocking=False):
                return self.reply(503, {"error": "Worker capacity reached"})
            try:
                if native_enabled(payload):
                    self.native_reply(payload)
                    return
                result = run_worker(payload)
            finally:
                slots.release()
            self.reply(200, result)
        except (ValueError, TypeError, KeyError):
            self.reply(400, {"error": "Invalid turn"})
        except Exception:
            self.reply(500, {"error": "Turn failed; inspect John tool results before retrying"})


if __name__ == "__main__":
    if not os.environ.get("HERMES_CHAT_KEY") or not os.environ.get("JOHN_CALLBACK_URL"):
        raise SystemExit("HERMES_CHAT_KEY and JOHN_CALLBACK_URL are required")
    httpd = ThreadingHTTPServer((os.environ.get("HERMES_BRIDGE_HOST", "0.0.0.0"),
                                int(os.environ.get("HERMES_BRIDGE_PORT", "8780"))), Handler)
    print(json.dumps({"port": httpd.server_address[1]}), flush=True)
    httpd.serve_forever()
