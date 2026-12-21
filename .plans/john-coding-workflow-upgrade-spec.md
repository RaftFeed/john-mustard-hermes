# John Coding Workflow & Worker Skill Parity Specification

Date: 2026-12-21  
Status: Approved by Owner (implemented via `/loop-judge`)  
Target Repo: `john-mustard-hermes` (`main`)

---

## 1. Goals & Problem Statement

Audit of the 2026-12-20/21 owner WhatsApp chatlog (`profiles/owner/state.db`) and live VPS configuration exposed concrete failures in John's self-update and coding experience compared to the owner's local `/using-skill` workflow:

1. **Broken multi-engine supervisor tracking:** `workflow_supervisor.py` persists a hardcoded `john-opencode-workflow-*` unit name before calling `launch()`, while `launch()` actually starts `john-codex-workflow-*` or `john-agy-workflow-*`. On the next tick, `unit_alive()` checks the wrong unit, assumes the worker died, and forces `blocked`.
2. **Fragile sandbox & unverified `agy` path:** `workflow_sandbox.py` hardcodes an NVM Node path (`v22.23.3`), sets `CODEX_HOME=/tmp/home/.codex` (triggering Codex temp-dir warnings), mounts `~/.gemini` read-only without a verified `bwrap` smoke test for `agy`, and mounts zero coding skills.
3. **Conflicting legacy VPS skills:** Active `agentic-coding` (21 KB), `john-runtime-verification`, legacy sections of `john-delegate-opencode`, and 6 leftover `john-smoke-*` directories teach John to bypass `john_workflow`, edit live configs via `sed`, patch `hermes-source` directly (`.pptx` `MIME_MAP`), push straight to `main`, and run manual `sleep 90 && deploy_host.py` units.
4. **Overly narrow evolution scope:** Workers cannot evolve `skills/*`, `native/personal_wa/*`, `native/model_tiers.json`, `bridge_resilience.py`, or intentionally updated test files even under explicit `setujui` review.
5. **Skill parity gap:** Local Codex/Agy uses `/using-skill`, `ponytail`, `systematic-debugging`, `verification-before-completion`, `project-context`, `search-first`, `security-review`, and `noslop`. VPS workers run bare with only a 15-line defensive prompt and zero `PROJECT_CONTEXT.md` discipline.
6. **Robotic / disconnected notifications:** Workflow status notices are stiff audit logs; `deploy_host.py`'s `notify_owner()` hardcodes `127.0.0.1:3010` and bypasses `shared_delivery.py` mirror context.

**Objective:** Keep `bwrap` isolation and the `acc` / `setujui` safety architecture intact, fix the P0 runtime bugs, expand controlled evolution via Tier 2 (`REVIEW_FILES`), bring `/using-skill` parity to both John and VPS Codex/Agy workers, unify coding routing for John and non-John repos, and deliver human-toned John notifications via a hybrid LLM relay.

---

## 2. Locked Decisions (Confirmed in Interview)

- **Sandbox:** Keep Linux `bwrap` isolation, read-only `.git` inside worker, isolated worktrees, offline test verification, and `deploy_host.py` rollback. Do not remove `bwrap`.
- **Tier 2 (`REVIEW_FILES`) expansion:** Open `skills/*` (excluding `skills/john-self-update/**` and `skills/john-coding-router/**`), `native/personal_wa/**`, `native/model_tiers.json`, `native/scripts/bridge_resilience.py`, and modifications to existing test files (`native/tests/test_*.py`, `tests/*.test.js`) when explicitly planned — **all strictly requiring `setujui <task_id> <sha12>`** (never auto-published after `acc`). Keep security/gate/workflow/identity/deploy/frozen files hard-blocked.
- **Notifications (Hybrid LLM Relay):** Supervisor cron stays `no_agent` (deterministic, zero tokens while idle). On key milestones (`awaiting_approval`, `blocked`, `completed`, `deploying`, and `deploy_host.py` completion), run one bounded lightweight LLM call to phrase the structured status in John's natural WA persona, append exact `task_id` and commands (`acc`/`setujui`/`revisi`/`batal`) deterministically outside LLM prose, fall back cleanly to a human-readable template on timeout/error, and mirror into owner DM context via `shared_delivery.py`.
- **Multi-Repo Coding Routing:** Create one clean `skills/john-coding-router/` skill mirroring `/using-skill`:
  - Changes to John's own repository -> strictly `john-self-update` (`john_workflow plan` -> `acc` -> worker -> verify -> publish/deploy).
  - Coding tasks on other repositories/projects on the VPS -> delegate to official `codex exec` / `agy -p` in the target project workspace (never raw Hermes file-editing loops), using the mounted worker skills.
  - Clean up conflicting legacy VPS skills (`agentic-coding`, `john-runtime-verification`, `john-smoke-*`, legacy hybrid sections).
- **Worker Skills Distribution:** Store a compact, versioned skill bundle in-repo at `native/worker_skills/`, deployed via Git and mounted read-only into the Codex/Agy sandbox (single source of truth).

---

## 3. Detailed Implementation Plan (P0 → P2)

### Phase P0 — Correctness, Sandbox Stability, Bridge Persistence & Skill Hygiene

#### P0.1 — Fix Multi-Engine Unit Tracking (`native/plugins/john/workflow_supervisor.py`)
- Add a single deterministic helper `worker_unit(engine, task_id, attempt)` returning:
  - `john-codex-workflow-<id>-<attempt>` for `codex`
  - `john-agy-workflow-<id>-<attempt>` for `agy`
  - `john-opencode-workflow-<id>-<attempt>` for `opencode`
- In `tick()`, resolve `engine = settings.get('worker_engine', 'opencode')` and persist `unit = worker_unit(engine, row['task_id'], row['attempt'])` **before** calling `launch()`.
- In `launch()`, reuse `worker_unit(...)` so DB and systemd unit name can never diverge.
- Preserve existing `recover()` behavior (stops whatever `row['unit']` is persisted).

#### P0.2 — Harden `bwrap` Sandbox for Codex & Agy (`native/scripts/workflow_sandbox.py`)
- **Dynamic Node resolution:** Instead of hardcoding `/home/ubuntu/.nvm/versions/node/v22.23.3`, derive the Node directory dynamically from `Path(argv[0]).resolve()` (walking up to the bin/node prefix) with fallback to `shutil.which('node')` or `INSTALL/bin/node`.
- **Non-`/tmp` `CODEX_HOME`:** Create a private writable `task / 'codex-home'` directory (`0o700`), bind-mount it at `/var/tmp/john-codex-home` (or `<task>/codex-home`), mount `~/.codex/auth.json` read-only inside it, and set `CODEX_HOME` to that non-`/tmp` path so Codex never emits `/tmp` helper-binary warnings.
- **`agy` sandbox support:** Verify `agy` binary + symlink resolution, mount `~/.gemini` read-only (plus writable per-task state/cache dirs if `agy` needs scratch writes inside `HOME`), and validate `agy` headless execution inside `bwrap` on VPS.
- **Read-only Worker Skills mount:** Mount `<release>/native/worker_skills` read-only into the sandbox at `/tmp/home/.agents/skills` and `/tmp/home/.codex/skills/john-worker` (and pass its path in `task.md`) so Codex and Agy can read the skills seamlessly without host exposure.

#### P0.3 — Persist WhatsApp `.pptx`/Office `MIME_MAP` Fix (`native/scripts/bridge_resilience.py`)
- Extend `patch_bridge_helpers(text)` idempotently to ensure `MIME_MAP` in upstream `bridge_helpers.js` includes `xls`, `ppt`, `pptx`, `csv`, `txt`, and `zip` (keeping existing `isForwarded` patch and byte-for-byte rollback intact).
- Add regression unit test verifying idempotency and exact rollback.

#### P0.4 — Single Coding Router & Legacy Skill Cleanup
- Create `skills/john-coding-router/SKILL.md` mirroring `/using-skill`:
  - **4-step pre-action gate:** inspect repo rules (`AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/AI_RULES.md`) -> read target files & owners/callers (no guessing, no `sed` on deploy-managed configs) -> route cleanly -> verify real behavior before reporting done.
  - **Route A (John repo):** hand off exclusively to `john-self-update` (`john_workflow plan`). Never patch John, `hermes-source`, or live `config.yaml` directly from chat.
  - **Route B (External/other repos on VPS):** run official `codex exec` (default `gpt-6.3-astra` medium) or `agy` (`gemini-helium-high` when requested) inside that project's directory with `native/worker_skills/` guidance; verify tests/diff before reporting.
- Trim `skills/john-delegate-opencode/SKILL.md` so legacy hybrid instructions cannot contradict `john-self-update` / `john-coding-router`.
- Update `native/scripts/deploy_host.py` and `native/scripts/provision_host.py` to install `skills/john-coding-router` as a managed symlink in `profiles/owner/skills/` (with rollback).
- **One-time VPS cleanup (after deploy verified):** archive/remove obsolete unmanaged skills on VPS (`agentic-coding`, `john-runtime-verification`, and `john-smoke-*`) from `profiles/owner/skills/` so John never loads conflicting instructions again.

---

### Phase P1 — Controlled Tier-2 Expansion, Worker Skill Parity & Hybrid LLM Relay

#### P1.1 — Two-Tier Scope Expansion (`native/plugins/john/workflow_scope.py`, `native/scripts/self_update_gate.py`, `native/plugins/john/workflow.py`)
- **Tier 1 (auto-publish after `acc` when all changed files are in plan):**
  - `native/plugins/john/<module>.py` (non-blocked, non-frozen, non-Tier-2)
  - `native/plugins/john_hour/<module>.py`
  - `dashboard/<file>.(js|css|html)`
  - `docs/**/*.md`, `PROJECT_CONTEXT.md`, `FEATURES.md`
  - New regression test files (`native/tests/test_*.py`, `tests/*.test.js` with status `A`)
- **Tier 2 (`REVIEW_FILES` / `REVIEW_PREFIXES` — worker may plan & edit, ALWAYS requires `setujui <task_id> <sha12>`):**
  - Core plugin logic: `native/plugins/john/tools.py`, `native/plugins/john/schemas.py`, `native/plugins/john/store.py`
  - Skills: `skills/<name>/**` **except** `skills/john-self-update/**` and `skills/john-coding-router/**`
  - Personal WA sidecar: `native/personal_wa/**`
  - Model policy: `native/model_tiers.json`
  - Bridge resilience overlay: `native/scripts/bridge_resilience.py`
  - Existing tests (status `M` on `native/tests/test_*.py` or `tests/*.test.js`): allowed **only** when explicitly listed in the approved plan (`scope`), always triggers `setujui` review (never auto-approved), and code changes still require either a new regression test or a verified failing-on-baseline/passing-on-candidate test proof.
- **Hard-Blocked (rejected at `plan` pre-flight AND `self_update_gate.py` pre-push):**
  - Six frozen files (`native/plugins/john/frozen.py`): `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`
  - Workflow/security/ingress/deploy core: `native/plugins/john/workflow*.py`, `frozen.py`, `identity.py`, `wa_hooks.py`, `local_machine.py`, `inbound.py`, `pending_action.py`, `locks.py`, `docs/AI_RULES.md`
  - Protected scripts & infra: all `native/scripts/**` except `native/scripts/bridge_resilience.py` (so `deploy_host.py`, `self_update_gate.py`, `workflow_sandbox.py`, `provision_host.py`, `owner_approvals.py`, etc. stay closed), `native/host/**`, `.github/**`, `package.json`, `native/worker_skills/**`, `skills/john-self-update/**`, `skills/john-coding-router/**`
  - File deletions (`D`), renames (`R`), non-`100644` modes/symlinks, >40 changed files.
- Keep `workflow_scope.py` as the **single source of truth** imported by both `workflow.py` (`plan` pre-flight + `covered_by_plan()`) and `self_update_gate.py` (`validate()`).

#### P1.2 — Versioned Worker Skills (`native/worker_skills/`) & Prompt Upgrade
- Add compact, portable Markdown skill guides in `native/worker_skills/`:
  - `using-skill.md` (routing & 4-step pre-action discipline)
  - `ponytail.md` (`lite` default: minimal complete diff, grep callers, no bloat)
  - `systematic-debugging.md` (root-cause first, no symptom patches)
  - `verification-before-completion.md` (Iron Law: fresh verification evidence before completion)
  - `project-context.md` (reconcile `PROJECT_CONTEXT.md` snapshot in the candidate patch)
  - `search-first.md` (check repo helpers/skills before inventing new code)
  - `security-review.md` (trust boundaries, SQL parameterization, no secret leaks)
  - `noslop.md` (plain, concise docs/comments/summaries)
- Upgrade `contract` in `workflow_supervisor.py` (`task.md`):
  - Point the worker explicitly to the mounted `worker_skills/` directory.
  - Align allowed-scope prose with the 2-tier model (`john_hour`, Tier 2 `REVIEW_FILES`, planned test edits).
  - Require `git log -n 5 -p -- <file>` before behavior changes and `PROJECT_CONTEXT.md` reconciliation (when relevant) inside the candidate patch.

#### P1.3 — Hybrid LLM Persona Relay for Workflow & Deploy Notices
- Create a small focused module `native/plugins/john/workflow_notice.py`:
  - Accepts a structured milestone dict (`kind`: `awaiting_approval` | `blocked` | `completed` | `deploying` | `deploy_done` | `deploy_failed`, `task_id`, `title`, `sha12`, `files`, `checks`, `blocker`, `risk`, `commands`).
  - For non-milestone / low-noise transitions (`queued`, `starting`, `running`, `cancelled`), use concise deterministic human-friendly WA text (no extra LLM call, no `"Dibatalkan / Dibatalkan"` or `"Penerimaan WhatsApp belum diketahui"` clutter).
  - For key milestones (`awaiting_approval`, `blocked`, `completed`, `deploy_done`, `deploy_failed`), invoke one bounded loopback 9Router chat completion (timeout `12s`, `max_tokens=220`, no tools, model from owner config/lightweight tier) to render 2–4 short natural lines in John's owner-DM persona (`Lord Rafid`, santai, zero em/en-dash, factual).
  - **Deterministic command block invariant:** Always append the exact command lines (`setujui <id> <sha12>`, `revisi <id> <catatan>`, `batal <id>`) and `task_id`/`sha12` **outside** LLM output, and validate/sanitize LLM output (strip em/en-dash, bound length); on any error/timeout, fall back seamlessly to the clean deterministic template.
- **Deploy completion notice (`deploy_host.py`):**
  - Replace hardcoded `127.0.0.1:3010` with dynamic bridge port resolution from `root / 'home/config.yaml'` (defaulting to `3010`).
  - Use `workflow_notice.render_deploy_notice(...)` (best-effort, short timeout, never fails deploy or rollback).
  - Mirror successful delivery into owner DM context (via `shared_delivery` / `bot_settings` `john.sent.*` pending fallback) so John's next DM turn sees the exact deploy notice that was sent.
- **Workflow supervisor delivery (`workflow_supervisor.py` / `workflow.py`):**
  - Store structured milestone payload or render via `workflow_notice` when emitting notices, keeping at-most-once claim-before-send and reconnect coalescing intact.

---

### Phase P2 — Pre-flight Plan Discipline & Anti-Premature-Cancel (`skills/john-self-update/`)

- Update `skills/john-self-update/SKILL.md` and `skills/john-self-update/references/plan-template.md`:
  - Require concrete code-read evidence (`file:line` or symbol name + observed current behavior) inside `Contoh gagal` and `Langkah` before calling `john_workflow plan` (prevents queuing jobs based on wrong assumptions like `deploy_host.py`'s `ensure_idle` order).
  - Explicitly forbid calling `cancel` when the owner asks a question about a job (e.g. *"Ngapain batal?"*): answer first, cancel only on explicit `batal <id>` or explicit owner confirmation.
  - Document the updated Tier 2 (`REVIEW_FILES`) list clearly so John informs the owner upfront when a plan will require `setujui`.
- Update `native/WORKFLOW.md`, `FEATURES.md`, and `PROJECT_CONTEXT.md` to reflect all changes.

---

## 4. Constraints & Invariants

- **Zero npm dependencies (ADR 001):** Node.js 22 built-ins only; `package.json` untouched.
- **Six frozen files untouched:** `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`.
- **Single-writer & claim-before-send preserved:** No second scheduler, no second WhatsApp transport, no replay of uncertain pushes or deliveries.
- **Test isolation preserved:** No test touches live `HERMES_HOME`, `bot.db`, credentials, or network. Existing test assertions preserved (new regression tests added).
- **Backward compatibility:** Existing `perbaiki john` / `update john` fast lane and `opencode` engine remain supported if selected in `model_tiers.json`.

---

## 5. Planned File Footprint

**Modified:**
- `native/plugins/john/workflow_supervisor.py` (engine-aware unit name + worker contract referencing `worker_skills/` & 2-tier scope)
- `native/scripts/workflow_sandbox.py` (dynamic Node path, non-`/tmp` `CODEX_HOME`, `agy` sandbox support, read-only `worker_skills/` mount)
- `native/scripts/bridge_resilience.py` (idempotent `MIME_MAP` patch in `patch_bridge_helpers()`)
- `native/plugins/john/workflow_scope.py` (expanded Tier 2 `REVIEW_FILES`/`REVIEW_PREFIXES` + planned existing-test rule)
- `native/scripts/self_update_gate.py` (consume expanded Tier 2 & planned existing-test rule from `workflow_scope.py`)
- `native/plugins/john/workflow.py` (integrate `workflow_notice.py` rendering & Tier 2 review checks)
- `native/scripts/deploy_host.py` (deploy `john-coding-router` symlink, dynamic bridge port + hybrid notice + mirror fallback in `notify_owner()`)
- `native/scripts/provision_host.py` (provision `john-coding-router` symlink)
- `skills/john-self-update/SKILL.md` & `skills/john-self-update/references/plan-template.md` (pre-flight read-evidence rule, no premature cancel, updated Tier 2 docs)
- `skills/john-delegate-opencode/SKILL.md` (remove conflicting legacy hybrid instructions)
- `native/WORKFLOW.md`, `FEATURES.md`, `PROJECT_CONTEXT.md`

**Created:**
- `native/plugins/john/workflow_notice.py` (hybrid LLM persona relay + deterministic command block + fallback)
- `native/worker_skills/` (`using-skill.md`, `ponytail.md`, `systematic-debugging.md`, `verification-before-completion.md`, `project-context.md`, `search-first.md`, `security-review.md`, `noslop.md`)
- `skills/john-coding-router/SKILL.md` (single coding router for John + non-John VPS projects)
- New regression tests:
  - `native/tests/test_workflow_multi_engine_unit.py` (unit name persistence & `recover()` for `codex`/`agy`/`opencode`, dynamic sandbox args & `worker_skills` mount)
  - `native/tests/test_workflow_tier2_scope.py` (Tier 2 allow/review/hard-block boundaries + planned existing test edit vs blocked existing test edit)
  - `native/tests/test_workflow_notice_relay.py` (hybrid LLM relay, deterministic command preservation, em-dash sanitization, timeout fallback, mirror fallback)
  - `native/tests/test_bridge_mime_map.py` (idempotent `MIME_MAP` `.pptx`/Office patch + rollback)

---

## 6. Verification & Acceptance Criteria

1. **Local checks:** `npm test` passes; all affected Python suites pass locally (`PYTHONUTF8=1`), including all 4 new test files.
2. **VPS isolated test gate:** Full `native/scripts/test_runtime.py --source <pinned-Hermes-source>` passes with zero failures/regressions.
3. **Real `bwrap` smoke verification on VPS (both engines):**
   - `codex` runs cleanly inside `workflow_sandbox.py` with zero `/tmp` `CODEX_HOME` warning and can read `/tmp/home/.agents/skills/ponytail.md`.
   - `agy` runs cleanly inside `workflow_sandbox.py` with mounted `~/.gemini` and can read the mounted skills.
4. **Live VPS skill cleanup verified:** `agentic-coding`, `john-runtime-verification`, and `john-smoke-*` removed/archived; `john-coding-router` and `john-self-update` active symlinks.
5. **Post-deploy live checks (separate from automated tests):**
   - Push to `main` -> GitHub Actions deploys cleanly -> active release matches SHA -> John sends a natural-toned WA deploy notice via the hybrid relay and retains it in DM context.
   - One real WA end-to-end test (`john_workflow plan` -> `acc` -> Codex worker -> verifier -> live deploy) completes without false `blocked` unit-name mismatch.

---

## 7. Assumptions & Open Questions (Confirm or Adjust Before Implementation)

1. **LLM model for hybrid notice relay:** Assumption is to use the owner profile's configured fast loopback route (`cx/gpt-6-luna` / `auxiliary.approval` or lightweight Gemini route on `localhost:20128/v1`) with `12s` timeout and immediate deterministic fallback — zero impact on supervisor latency or delivery reliability.
2. **Optional per-job engine choice:** Assumption is to keep `codex` (`gpt-6.3-astra` medium) as default from `model_tiers.json` and optionally accept `engine` (`codex` | `agy`) on `john_workflow plan`/`start` later only if needed (skipped in this batch per `ponytail lite` unless you want it now).
3. **Existing test modifications (`status == 'M'`):** In Tier 2, allowing edits to existing tests requires the exact test path to be listed in the approved plan's `scope` AND still triggers `setujui <task_id> <sha12>` so the owner always inspects test diffs before publication.
