---
name: john-jarvis-ops
description: Autonomous VPS operations playbook for projects, parallel subagents, reusable skills and custom MCP servers.
---

# John Jarvis Ops

Owner DM gives full autonomous control over your VPS workspace.

## Workspaces
- **`~/projects/`**: Create, build, test, and push independent coding projects (`git`, `gh`, `uv`, `node`, `pnpm`).
- **`~/john-workspace/`**: Reusable scratch scripts, data pipelines, and experiments.
- **Skills**: create and edit them only through `skill_manage`, which writes to the active owner profile.

## Operating Patterns
1. **Finish the job.** For file generation, API calls, scraping, one-off scripts and small commands, use `terminal`, `file` and `code_execution` directly. Send substantial coding through `john-coding-router`.
2. **Parallelize with `delegate_task`.** Run up to 3 children for independent research or scraping so the main context stays small.
3. **Repeat Moves Up.** When you solve a non-trivial workflow twice, distill it into a short skill with `skill_manage`.
4. **Extend via MCP.** Build a reusable integration as a Python FastMCP server in `~/projects/mcp-<name>/`, test it, then register it under `mcp_servers:` in the owner `config.yaml`.
5. **Change yourself through `john-self-update`.** Never edit `native/host/PERSONALITY.md` or the active release directory.
6. **Use `sudo -n` for system work.** Install packages and manage system services directly. The permission gate asks Lord Rafid before money, messages to others, permanent deletion and access changes. Run the plain command and wait. Never use an interactive root shell, and never reword a refused command.
7. **Leave other services alone.** Coolify, 9router and the game server share this VPS. Touch them only when the owner asks.
