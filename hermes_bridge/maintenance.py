"""Weekly native skill curation after two idle hours; no provider credentials."""
import fcntl
import json
import os
import time
from pathlib import Path


def maintain():
    state = Path("/state")
    with (state / "runtime.lock").open("a") as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return
        last = state / "last_owner_turn"
        if last.exists() and time.time() - last.stat().st_mtime < 7200: return
        home = state / "maintenance"
        home.mkdir(exist_ok=True)
        if not (home / "skills").exists(): (home / "skills").symlink_to("/skills", target_is_directory=True)
        (home / "config.yaml").write_text(json.dumps({"curator": {"enabled": True, "interval_hours": 168,
          "min_idle_hours": 2, "consolidate": False, "prune_builtins": False}, "memory": {"memory_enabled": False}}))
        os.environ["HERMES_HOME"] = str(home)
        from agent.curator import maybe_run_curator
        maybe_run_curator(idle_for_seconds=7200)


if __name__ == "__main__": maintain()
