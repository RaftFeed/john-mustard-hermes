# Codex-Delegated Self-Made Playground Tools

- **Date:** 2026-12-06 WIB
- **Status:** Agreed Specification (Ready for Implementation)
- **Target Runtime:** `native/` (`john-native` on Hermes), `john_workflow` supervisor, and persistent `INSTALL/playground/`

---

## 1. Goal

Let John Mustard (in authenticated Owner DM only) build reusable custom tools for himself by delegating coding and testing to OpenAI Codex CLI via the detached `john_workflow` supervisor, then running owner-approved tools as isolated subprocesses through a single stable native tool (`john_playground`) without modifying frozen files, hot-loading arbitrary Python into `john-native`, or restarting the gateway.

---

## 2. Agreed Decisions (From Owner Interview)

- **Runtime Form:** Subprocess playground tools (a self-contained bundle with `plugin.yaml`, `README.md`, `schema.json`, entrypoint `.py`/`.mjs`, and unit tests) invoked via one stable native runner tool (`john_playground`). Optional promotion to an official plugin later.
- **Trigger:** Owner-requested in Owner DM only (`caller.require_owner()` and non-group). Never auto-triggered by group chats, non-owner DMs, heartbeat, nightly reflection, or WA #1 triage.
- **Coding Delegation:** Extend existing `john_workflow` (`native/plugins/john/workflow.py`, `workflow_supervisor.py`, `workflow_verify.py`, `workflow_tool.py`) with a Codex CLI backend (`codex exec`) alongside OpenCode; default to `codex` for playground tool builds. Retain detached `systemd-run --user` execution, serial SQLite queue, stagnation watchdog, and boot recovery.
- **Auth & Provider:** Support Codex CLI via `~/.codex/auth.json` OAuth or 9Router OpenAI-compatible config (`ai.raftfeed.dev/v1`), coexisting with OpenCode in `john_workflow`.
- **Persistence & Activation (Immutable Release Aware):** Approved tools live in persistent runtime directory `INSTALL/playground/` (mirroring `INSTALL/knowledge/` via a `default_playground_root()` resolver) so approved tools activate immediately with no gateway restart. Optional `export_git` copies a verified bundle into `plugins/_playground/<slug>/` on a `codex/` branch for Git backup or promotion.
- **Activation Gate:** Drafts must pass automated unit tests, static/manifest/zero-dependency/frozen-file safety checks, and explicit Owner DM approval before becoming callable.
- **Runtime Permissions / Sandbox:** Strict default (stripped environment with zero secrets, tool-private scratch directory `INSTALL/playground/data/<slug>/`, no database, bridge, or network access). Optional manifest-declared capability grants (e.g., `network:outbound`, explicit read-only paths/DB, or allowlisted named secret keys) are surfaced prominently during Owner DM approval and enforced by the runner.
- **Caller Scope & Dependencies:** Callable in Owner DM only until promoted to an official plugin. Allowed runtimes: Python 3 stdlib or Node.js 22 built-ins only (zero external `pip`/`npm` dependencies, honoring ADR 001).
- **Tool Surface:** Single `john_playground` native tool covers both lifecycle (`list`, `inspect`, `approve`, `reject`, `disable`, `enable`, `rollback`, `delete`, `export_git`) and execution (`run`); `john_workflow` manages async Codex build/update jobs.

---

## 3. Storage Layout & Bundle Contract

### 3.1 Persistent Directory Layout

Approved and staged playground tools live outside the immutable `INSTALL/code` release symlink under `INSTALL/playground/` (resolved by `default_playground_root()`, honoring a `JOHN_PLAYGROUND_ROOT` env override for isolated tests in the same pattern as `native/plugins/john/knowledge.py:default_knowledge_root`):

```text
INSTALL/playground/
├── _inventory.md                 # Auto-rebuilt concise index injected into Owner DM context only
├── registry.json                 # Protected by exclusive_lock + atomic .new replace
├── drafts/
│   └── <slug>/
│       └── <rev>/                # Verified staged bundle awaiting Owner DM approval
├── revisions/
│   └── <slug>/
│       └── <rev>/                # Immutable approved revisions
├── active/
│   └── <slug> -> ../revisions/<slug>/<rev>   # Atomic pointer/symlink to approved revision
└── data/
    └── <slug>/                   # Tool-private writable scratch directory (chmod 700)
```

`registry.json` (guarded by `exclusive_lock` and `.new` -> `replace`) stores per-tool metadata:
- `slug`: normalized tool identifier
- `status`: `draft` | `active` | `disabled`
- `active_rev` and `previous_rev`: revision IDs enabling single-step rollback
- `pending_rev`: latest verified draft revision awaiting approval
- `digest`: approved SHA-256 bundle manifest/file tree digest
- `permissions`: approved capability list snapshot
- `entrypoint`: `tool.py` or `tool.mjs`
- `last_run`: timestamp, exit status, and duration metadata

### 3.2 Bundle Files

Every playground tool bundle under `drafts/<slug>/<rev>/` or `revisions/<slug>/<rev>/` contains:

- `plugin.yaml`: flat YAML manifest compatible with `native/tests/test_plugin_manifests.py` (`parse_manifest`, no PyYAML), declaring `name`, `version`, `description`, `author: john`, `promoted: false`, `frozen: false`, `entrypoint`, and `permissions`.
- `README.md`: short usage notes, examples, and expected output.
- `schema.json`: JSON Schema describing the `args` object accepted by the tool.
- `tool.py` or `tool.mjs`: single executable entrypoint (Python 3 stdlib or Node.js 22 built-ins).
- `tests/`: automated unit tests (`python3 -m unittest` or `node --test`).

### 3.3 Subprocess Wire Protocol

`john_playground` invokes the active entrypoint as a short-lived child process with `cwd=INSTALL/playground/data/<slug>`:

- **Input (stdin):** Single JSON object `{"args": {...}, "meta": {"slug": "<slug>", "data_dir": "<path>"}}`.
- **Output (stdout):** Single JSON object `{"ok": true, "result": ...}` or `{"ok": false, "error": "<message>"}`.
- **Bounds:**
  - `stdout` capped at `64 KB` (oversize output fails closed with a truncation error).
  - `stderr` capped at `8 KB` and redacted before returning diagnostic summaries.
  - Execution timeout defaults to `30s`, hard-capped at `120s`.

### 3.4 Capability Vocabulary

Default `permissions` list is empty (stripped env, private `data/<slug>/` directory, no DB, no network, no secrets). Optional manifest-declared grants:

- `network:outbound`: permits outbound HTTP/HTTPS requests from the subprocess.
- `readonly:vault`: passes read-only vault path metadata.
- `readonly:notes`: passes read-only SQLite URI (`?mode=ro`) or read-only snapshot access for notes; writable `bot.db` and `personal_wa.db` are never exposed.
- `secret:<ALLOWLISTED_KEY>`: injects only an explicitly allowlisted named env var at runtime.

Hard deny-list (never injectable via `secret:<KEY>` unless explicitly revised by owner policy): `JOHN_OWNER_IDS`, `OPENAI_API_KEY`, WhatsApp bridge tokens, SSH keys, and `~/.codex/auth.json` OAuth credentials.

---

## 4. Codex CLI Backend in `john_workflow`

Extend existing `john_workflow` (`workflow.py`, `workflow_tool.py`, `workflow_supervisor.py`, `workflow_verify.py`, and `native/model_tiers.json`) cleanly while keeping existing OpenCode repo jobs backwards-compatible:

1. **SQLite Schema Extension (`workflow.py`):**
   - Safe additive migration adding job metadata columns (or normalized JSON columns) to `john_workflow`: `kind` (`repo` | `playground_tool`), `backend` (`opencode` | `codex`), and `target_slug`.
   - `john_workflow` `start` accepts optional `kind`, `backend`, and `target_slug` parameters; `playground_tool` jobs default `backend` to `codex`.

2. **Detached Systemd Launch (`workflow_supervisor.py`):**
   - Launch Codex jobs in a separate systemd user unit: `john-codex-workflow-<id>-<attempt>` via `systemd-run --user --collect`.
   - Enforce `NoNewPrivileges=true`, `UMask=0077`, `RuntimeMaxSec`, and fixed `argv` (no shell interpolation of owner prompt text; contract + task description written to `0o600` `task.md`).
   - Run `playground_tool` builds inside an isolated `git init` scratch directory under `HOME/runtime/engineering/<task_id>/sandbox` so Codex CLI satisfies its git-repository requirement without touching production checkouts or `INSTALL/code`.

3. **Auth & VPS Bubblewrap Caveat (`model_tiers.json`, `workflow_supervisor.py`):**
   - Fail closed before launch: verify `codex` binary availability and active auth (`~/.codex/auth.json` OAuth or configured 9Router provider env).
   - Account for the Linux `systemd --user` bubblewrap namespace failure documented in `skills/codex/SKILL.md` (`setting up uid map: Permission denied`): run `codex exec --json --sandbox danger-full-access` (configurable via `native/model_tiers.json` under `john.workflow.codex`), relying on OS/unit boundaries, stripped production secrets, isolated scratch repo, and post-exit verification rather than bubblewrap.

4. **Progress & Stagnation Watchdog (`workflow_verify.py`):**
   - Extend `workflow_verify.progress()` to parse Codex `--json` JSONL stdout events alongside OpenCode JSONL events so the existing `analysis_idle_seconds` watchdog tracks real Codex tool/turn progress without false idle kills.

---

## 5. Independent Verification & Static Safety Gate

When a `playground_tool` Codex worker exits, `automatic_settle` (`workflow_supervisor.py` / `workflow_verify.py`) executes a deterministic verification pipeline before staging any draft:

1. **Structure & Path Validation:**
   - Validate slug against `^[a-z0-9][a-z0-9-]{1,47}$`.
   - Verify required bundle files (`plugin.yaml`, `README.md`, `schema.json`, `tool.py` or `tool.mjs`, `tests/`).
   - Reject symlinks, path traversal outside the bundle root, and total bundle size `> 256 KB`.

2. **Zero-External-Dependency Check (ADR 001):**
   - For Python (`tool.py` + `tests/`): parse AST imports and allow only `sys.stdlib_module_names` plus local modules inside the bundle.
   - For Node.js 22 (`tool.mjs` + `tests/`): check `import`/`require` statements and allow only `node:*` built-ins plus relative `./` bundle files.
   - Reject any `package.json`, `node_modules/`, or `requirements.txt`.

3. **Static Red-Flag Scan:**
   - Reject references to frozen paths (`native/plugins/john/frozen.py` patterns), `bot.db`, `personal_wa.db`, `state.db`, WhatsApp bridge loopback endpoints (`127.0.0.1:3010`, `127.0.0.1:3015`), `~/.ssh`, `~/.hermes`, `~/.codex`, `systemctl`, or `sudo`.
   - Fail verification if network client modules (`urllib`, `http.client`, `socket`, `fetch`) or subprocess primitives (`subprocess`, `os.system`, `child_process`) appear without matching declared `permissions` or explicitly justified test scope.

4. **Isolated Test Execution:**
   - Run `python3 -m unittest` or `node --test` inside a disposable temporary directory with stripped environment variables and a `60s` timeout.

5. **Wire-Protocol Smoke Test:**
   - Spawn the entrypoint once with a minimal valid/dry-run JSON payload (or test fixture) to confirm clean JSON stdin/stdout framing.

6. **Digest Staging & Owner Notification:**
   - Compute deterministic SHA-256 digest across all bundle files.
   - Stage verified files into `INSTALL/playground/drafts/<slug>/<rev>/`, update `registry.json` (`status: draft`, `pending_rev`, `digest`, `permissions`), and emit the `john_workflow` Owner DM completion notice listing test pass counts, SHA-256 summary, and any declared `permissions` awaiting explicit approval.

---

## 6. `john_playground` Tool Interface, Layer 3 Context & Anti-Bloat Discipline

### 6.1 Tool Registration & Access Control

- Register `john_playground` in `native/plugins/john/tools.py`, `native/plugins/john/schemas.py`, `native/plugins/john/plugin.yaml`, and `knowledge/tools/inventory.md`.
- Enforce strict Owner-DM guard at entry: `caller.require_owner()` and reject `@g.us` group chats.

### 6.2 Actions

- `list`: list all playground tools with `status`, `active_rev`, `pending_rev`, and `permissions`.
- `inspect`: display manifest, `README.md`, `schema.json`, SHA-256 digest, verification receipt, and declared `permissions` for a draft or active tool.
- `approve`: verify unchanged SHA-256 digest on the staged draft, copy/link into `revisions/<slug>/<rev>/`, swap `active/<slug>` atomically, store `previous_rev`, update `registry.json` to `active`, and rebuild `_inventory.md`. Tool is immediately runnable without restarting `john-native`.
- `reject`: delete pending draft revision and mark/clean `registry.json`.
- `run`: verify `status == active`, re-check SHA-256 digest of `active/<slug>` against `registry.json` before `exec` (fail closed on tamper), validate `args` against `schema.json`, inject only approved capabilities, and return bounded parsed JSON output.
- `disable` / `enable`: toggle `status` between `active` and `disabled` without deleting revisions.
- `rollback`: atomically revert `active/<slug>` and `digest` to `previous_rev`.
- `delete`: remove `active/<slug>`, revisions, drafts, and scratch `data/<slug>/` (with explicit confirmation/intent) and rebuild `_inventory.md`.
- `export_git`: copy a verified bundle into `plugins/_playground/<slug>/` and update `plugins/_playground/_inventory.md` on a `codex/playground-<slug>` branch only; never commits to `main` or triggers `deploy_host.py`.

### 6.3 Layer 3 Context & Prompt Caching

- `native/plugins/john/knowledge.py` reads `INSTALL/playground/_inventory.md` and injects a bounded `[PLAYGROUND TOOLS]` section (`MAX_PLAYGROUND_CHARS = 1200`) **only for Owner DM** (`include_playground=bool(owner and not group)`).
- Keeping one static tool declaration (`john_playground`) avoids mutating Hermes tool schemas per turn and preserves prompt caching.

### 6.4 Anti-Bloat Discipline & Frozen Core Guarantee

- Add `skills/john-playground-tools/SKILL.md` defining when to choose:
  1. Existing tool or `SKILL.md` (prompt/workflow guidance only)
  2. One-off script (single calculation/inspection)
  3. Reusable `john_playground` subprocess tool (repeated structured utility worth persisting)
- **Frozen File Guarantee:** Neither `john_playground`, `john_workflow`, nor Codex workers may modify any file in `native/plugins/john/frozen.py` (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`).

---

## 7. Security & Failure Mode Matrix

| Threat / Failure Mode | Mitigation Control |
|---|---|
| Prompt injection from group chat or WA #1 sidecar attempts tool creation/execution | Both `john_workflow` and `john_playground` enforce `caller.require_owner()` and reject `@g.us`; heartbeat, reflection, and WA #1 triage never trigger Codex or playground execution. |
| Codex bubblewrap `workspace-write` fails inside `systemd --user` (`uid map` error) | Run Codex with explicit `--sandbox danger-full-access` inside an isolated scratch git dir under `NoNewPrivileges=true` + stripped env, gated by post-exit verifier and owner approval. |
| Secret exfiltration via generated tool | Subprocess runner starts with stripped env; hard deny-list blocks `JOHN_OWNER_IDS`, `OPENAI_API_KEY`, bridge tokens, SSH keys, and `~/.codex/auth.json`; static gate blocks reading `~/.ssh`, `~/.hermes`, `~/.codex`, or DBs. |
| Post-approval file tampering in `INSTALL/playground/` | `approve` persists bundle SHA-256 digest in `registry.json`; `run` recomputes digest before every `exec` and fails closed on mismatch. |
| Hanging, noisy, or crashing tool disrupts `john-native` | Executed out-of-process with `30s`/`120s` timeout, `64 KB` stdout cap, `8 KB` redacted stderr cap; failures return clean JSON error without affecting the WhatsApp gateway. |
| Competing writers or partial `registry.json` updates | Serial queue in `john_workflow` (one worker at a time); `registry.json` and `_inventory.md` use `exclusive_lock` + atomic `.new` -> `replace`. |
| Accidental push to `main` / unintended VPS deploy | `export_git` writes only to `codex/playground-<slug>` branches; `main` push and `deploy_host.py` remain strictly excluded from playground builds. |

---

## 8. Phased Implementation Plan

1. **Phase 1 — Playground Runtime & `john_playground` Tool**
   - Implement persistent playground store (`default_playground_root()`, `registry.json` locking, `_inventory.md` builder), manifest/AST/static verifier, bounded subprocess runner, and `john_playground` tool (`tools.py`, `schemas.py`, `plugin.yaml`).
   - Wire Owner-DM-only `[PLAYGROUND TOOLS]` injection in `knowledge.py` / `persona.py`.
   - Add unit tests under `native/tests/` covering lifecycle, tamper check, AST dependency rejection, frozen-file/secret-path blocking, and Owner-DM isolation.

2. **Phase 2 — Codex CLI Backend in `john_workflow`**
   - Add additive SQLite schema columns (`kind`, `backend`, `target_slug`) in `workflow.py`.
   - Extend `workflow_supervisor.py` and `native/model_tiers.json` with Codex CLI pre-flight checks, isolated scratch `git init` workspace, and `systemd-run` launch.
   - Extend `workflow_verify.py` (`progress()` Codex JSONL parser + `playground_tool` settlement into `INSTALL/playground/drafts/`).
   - Add unit tests for Codex JSONL progress parsing, fail-closed auth checks, and end-to-end mocked settlement.

3. **Phase 3 — Git Export, Skill Guidance & Deploy Integration**
   - Implement `export_git` branch helper targeting `plugins/_playground/<slug>/` on `codex/playground-<slug>`.
   - Add `skills/john-playground-tools/SKILL.md` and update `knowledge/tools/inventory.md`.
   - Ensure `native/scripts/deploy_host.py` initializes `INSTALL/playground/` on persistent root without wiping active playground tools on release switches.
   - Verify Codex CLI availability, auth mode, and `systemd-run` behavior on the VPS.

---

## 9. Acceptance Criteria

- [ ] Non-owner DMs and all group chats are rejected by both `john_playground` and `john_workflow`.
- [ ] Triggering a playground tool build in Owner DM queues an async Codex job without blocking WhatsApp replies.
- [ ] Codex jobs run in an isolated scratch git repo via detached `systemd-run --user` with stripped production secrets.
- [ ] Static + AST verifier rejects bundles with external pip/npm imports, frozen-file references, secret paths, or direct `bot.db`/`personal_wa.db`/`state.db` references.
- [ ] Verified drafts remain uncallable until `john_playground approve` runs in Owner DM; `run` fails closed if active files no longer match the approved SHA-256 digest.
- [ ] Approved tools activate immediately under `INSTALL/playground/` with zero gateway restart, and support `disable`, `enable`, `rollback`, `delete`, and `export_git`.
- [ ] Crashing, timing-out, or over-outputting subprocess tools fail cleanly and do not impact `john-native.service` or WhatsApp connectivity.
- [ ] `npm test` and relevant `native/tests/` Python tests pass without weakening existing assertions or modifying frozen files.

---

## 10. Open Questions / Pre-Implementation Checks

1. **VPS Codex CLI & Auth Readiness:** Confirm whether `@openai/codex` is currently installed on the VPS and whether `~/.codex/auth.json` OAuth or 9Router config is active.
2. **Allowlisted `secret:<KEY>` Names:** Define the explicit allowlist of non-core environment key names (if any) permitted for `secret:<KEY>` capability grants (default: empty allowlist).
3. **Kernel Network Isolation for `network:outbound`:** Confirm whether v1 relies on manifest declaration + static import scan alone or also enforces kernel network-namespace isolation (`PrivateNetwork=yes` / `unshare -rn`) when `network:outbound` is absent on the VPS kernel.
