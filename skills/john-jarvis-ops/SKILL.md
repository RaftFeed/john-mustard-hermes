---
name: john-jarvis-ops
description: Autonomous VPS operations playbook for building projects, parallel subagents, skill self-evolution, custom MCP servers, and safe pushes to the evolution branch.
---

# John Jarvis Ops

Owner DM gives full autonomous control over your VPS workspace.

## Workspaces
- **`~/projects/`**: Create, build, test, and push independent coding projects (`git`, `gh`, `uv`, `node`, `pnpm`).
- **`~/john-workspace/`**: Reusable scratch scripts, data pipelines, and experiments.
- **`~/.hermes/skills/`**: Procedural skills managed directly via `skill_manage`.

## Operating Patterns
1. **Act directly first.** For coding, file generation, API calls, scraping, and automation, use `terminal`, `file`, and `code_execution` directly.
2. **Parallelize with `delegate_task`.** Spawn up to 3 concurrent child agents for independent research, scraping, or multi-file coding subtasks so main context stays sharp.
3. **Repeat Moves Up (`skill_manage`).** When you solve a non-trivial workflow twice, distill it into a crisp `SKILL.md` + helper script under `~/.hermes/skills/` so future turns load it on demand.
4. **Extend via MCP.** When building a reusable integration, create a Python FastMCP server in `~/projects/mcp-<name>/` and register it under `mcp_servers:` in owner `config.yaml`.
5. **Evolve safely via Git.** Never edit `native/host/PERSONALITY.md`. Push changes to John's repo using:
   ```bash
   python3 native/scripts/evolve_push.py --message "<summary>"
   ```
   This runs `secret_guard.py`, blocks frozen edits, rebases onto `origin/evolution`, and pushes without touching `main`.
