"""Credential-free sandbox entry point. Only the current turn's scoped RPC token arrives on stdin."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import fcntl
import time
from pathlib import Path


def prepare_home(payload, home, state):
    state.mkdir(parents=True, exist_ok=True)
    session = str(payload.get("session_key", ""))
    if not session or len(session) > 64 or any(c not in "0123456789abcdef" for c in session):
        raise ValueError("Invalid owner session")
    profile = state / "profiles" / session
    profile.mkdir(parents=True, exist_ok=True)
    for name in ["memories", "lsp", "checkpoints", "sessions"]:
        # Owner executions share a lock: stable owner memory has no concurrent
        # writers, while session transcripts/LSP bookkeeping remain distinct.
        target = (state if name in ("checkpoints", "memories") else profile) / name
        target.mkdir(exist_ok=True)
        (home / name).symlink_to(target, target_is_directory=True)
    (home / "skills").symlink_to(Path("/skills"), target_is_directory=True)
    (home / "state.db").symlink_to(state / "state.db")
    config = {
        "tools": {"tool_search": {"enabled": "off"}},
        "mcp_servers": {"john": {"url": payload["callback_url"].rstrip("/") + "/mcp",
                                  "headers": {"Authorization": "Bearer " + payload["turn_token"]}}},
        "terminal": {"backend": "local", "cwd": "/workspace", "env_passthrough": []},
        "skills": {"external_dirs": ["/john-skills"]},
        "memory": {"memory_enabled": True, "user_profile_enabled": True},
        "approvals": {"mode": "off"},
        "browser": {"backend": "browser-use", "cdp_url": "http://127.0.0.1:9222", "use_real_profile": False},
        "delegation": {"max_concurrent_children": 1, "max_iterations": 5, "max_spawn_depth": 1},
        "lsp": {"enabled": True, "install_strategy": "manual"},
        "checkpoints": {"enabled": True, "max_snapshots": 20},
    }
    for server in payload.get("external_servers", []):
        name = server["name"]
        if name == "john" or not name.replace("_", "").isalnum():
            raise ValueError("Invalid external server")
        config["mcp_servers"][name] = {"url": server["url"], "headers": server.get("headers", {})}
        if server.get("allowedTools") is not None:
            config["mcp_servers"][name]["tools"] = {"include": server["allowedTools"]}
    (home / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    browser_workspace = Path("/workspace/.browser") / session
    browser_workspace.mkdir(parents=True, exist_ok=True)
    os.environ.update(HERMES_HOME=str(home), HERMES_NATIVE_TOOLS_ENABLED="true", HERMES_ADVANCED_TOOLS_ENABLED="true",
                      HERMES_OWNER_STATE_DIR=str(state), TERMINAL_ENV="local", TERMINAL_CWD="/workspace",
                      TERMINAL_TIMEOUT="120", HERMES_SESSION_PLATFORM="api_server", BROWSER_CDP_URL="http://127.0.0.1:9222",
                      BH_AGENT_WORKSPACE=str(browser_workspace))
    return profile


def main():
    payload = json.load(sys.stdin)
    try: os.setsid()
    except OSError: pass
    runs = Path("/state/runs")
    runs.mkdir(exist_ok=True)
    token = payload["turn_token"]
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token): raise ValueError("Invalid token")
    marker = runs / token
    marker.write_text(str(os.getpid()))
    with tempfile.TemporaryDirectory(prefix="john-owner-") as directory:
        home, state = Path(directory), Path("/state")
        prepare_home(payload, home, state)
        lock = (state / "runtime.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        (state / "last_owner_turn").touch()
        for source in Path(__file__).with_name("bundled_skills").glob("*"):
            target = Path("/skills") / source.name
            if source.is_dir() and not target.exists():
                shutil.copytree(source, target)
        with contextlib.redirect_stdout(sys.stderr):
            from worker import run
            result = run(payload)
        (state / "last_owner_turn").touch()
        json.dump(result, sys.stdout)
    marker.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        json.dump({"completed": False, "failed": True, "error_code": "WORKER_EXCEPTION"}, sys.stdout)
