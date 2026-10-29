"""Owner workspace CLI for snapshots, diagnostics and deterministic skill maintenance."""
import argparse
import json
import os
import subprocess
from pathlib import Path


def workspace(value):
    target = Path(value).resolve()
    if target != Path("/workspace") and Path("/workspace") not in target.parents:
        raise ValueError("Operation must stay inside /workspace")
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["checkpoint", "snapshots", "restore", "diagnostics", "curator"])
    parser.add_argument("--project", default="/workspace")
    parser.add_argument("--snapshot")
    args = parser.parse_args()
    project = workspace(args.project)
    if args.action == "diagnostics":
        commands = []
        if (project / "tsconfig.json").exists(): commands.append(["tsc", "--noEmit", "-p", str(project)])
        if list(project.glob("*.py")) or (project / "pyproject.toml").exists(): commands.append(["pyright", str(project)])
        results = []
        for command in commands:
            result = subprocess.run(command, cwd=project, text=True, capture_output=True, timeout=90)
            results.append({"command": command[0], "exit_code": result.returncode, "output": (result.stdout + result.stderr)[-12000:]})
        print(json.dumps({"diagnostics": results})); return
    if args.action == "curator":
        # No turn credentials, LLM consolidation, or global memory writes during maintenance.
        from agent.curator import maybe_run_curator
        print(json.dumps(maybe_run_curator(idle_for_seconds=7200) or {"status": "not_due"}, default=str)); return
    from tools.checkpoint_manager import CheckpointManager
    manager = CheckpointManager(enabled=True)
    if args.action == "checkpoint":
        manager.new_turn()
        print(json.dumps({"created": manager.ensure_checkpoint(str(project), reason="owner request")}))
    elif args.action == "snapshots": print(json.dumps(manager.list_checkpoints(str(project)), default=str))
    else:
        if not args.snapshot: raise ValueError("Snapshot ID required")
        print(json.dumps(manager.restore(str(project), args.snapshot, safe=True), default=str))


if __name__ == "__main__": main()
