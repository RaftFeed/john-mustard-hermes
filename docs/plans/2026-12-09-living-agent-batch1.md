# Living Agent Batch 1 Implementation Plan

**Goal:** Implement the heartbeat, urgent WhatsApp and memory-retrieval batch selected by the owner from the audit handoff.

**Architecture:** Extend existing native cron, SQLite delivery claims and selective Markdown retrieval. Keep native cron as the sole scheduler and use Python standard-library code. Urgent alerts use deterministic owner-DM delivery; ordinary heartbeat signals retain bounded model triage.

**Spec:** Owner-provided audit handoff, Batch 1, selected on 2026-12-09.

## Constraints and design

- No npm dependencies; no frozen-file changes or altered existing test assertions.
- Preserve current owner authorization at execution, captured owner aliases, paused state and unknown-delivery replay guards.
- Ordinary heartbeat active hours stay 08:00-21:00 WIB; urgent checks run every five minutes 07:00-21:00 WIB.
- Use existing heartbeat configuration to manage both cron jobs. Existing configured heartbeats install the urgent companion on their next tick.
- Alert lookback becomes 14 hours, covering the overnight gap. Send one complete bounded alert at a time and mark only that alert delivered.
- Suppressed fingerprints receive a separate two-hour evaluation cooldown, without pretending a notification was sent. New fingerprints remain eligible.
- Prune completed time-slot claims older than two days; retain uncertain alert claims while their alerts remain eligible.
- Owner-DM corrections are always loaded within a 600-character budget. Topic hints support Indonesian suffixes and at most ten terms.
- On-demand retrieval considers retained daily summaries (up to 14 days), preserving latest-two continuity without hints and strict caller isolation.

## Approaches

The selected approach closes existing feedback/retrieval gaps in the production modules. A new scheduler or memory service would duplicate existing infrastructure. Adding email intake is a separate batch with its own trust boundary.

## Review focus

- A new alert after another send in the same 30-minute slot must still arrive.
- An uncertain send must never be replayed; unrelated new alerts remain eligible.
- URLs and attendance codes must survive deterministic rendering intact.
- Private people, owner episodes and other chats must not leak to restricted callers.
- Cron configuration, reconfiguration, pause and automatic companion installation must be idempotent and truthful on partial failure.

## Tasks

### 1. Heartbeat and alert reliability

Files: `native/plugins/john/heartbeat.py`, `personal_wa_triage.py`, new regression tests.

- [x] Reproduce suppression re-evaluation, overnight loss and same-slot alert delivery failures with isolated fixtures.
- [x] Add suppression state, safe claim pruning, deterministic per-alert delivery and `urgent_only=True` tick support.
- [x] Extend lookback to 14 hours and preserve fast-path debounce.
- [x] Run existing and new heartbeat/personal-WA regressions.

### 2. Urgent cron lifecycle

Files: `heartbeat.py`, `cron_notices.py`, new cron lifecycle regressions.

- [x] Add failing tests for five-minute no-agent companion creation, pause/resume, captured scope and partial failures; retain existing duplicate-cleanup regression.
- [x] Install scripts and configure/status/pause wiring using existing native business cron calls.
- [x] Install the companion on the next authorized existing heartbeat tick without requiring reconfiguration.
- [x] Run cron and heartbeat regressions.

### 3. Selective memory retrieval

Files: `knowledge.py`, new retrieval regressions; preserve existing persona authority gates.

- [x] Reproduce missing corrections/people/older summaries and suffix misses with fixtures.
- [x] Extend bounded selective retrieval and ten-term hints.
- [x] Verify both owner retrieval and restricted caller isolation, including old no-hints behavior.

### 4. Verification and delivery

- [x] Review changes and callers against the review focus and repository contracts.
- [x] Run `npm test` and relevant isolated native Python modules: 31 Node passes/1 skip; 158 Python passes. Full pinned-Hermes integration remains the VPS deployment gate.
- [x] Compact and reconcile `PROJECT_CONTEXT.md`, retaining current constraints and at most five checkpoints.
- [x] Commit task-owned paths only; push configured GitHub branch and verify remote SHA. Implementation `0bc0de8` is pushed; GitHub run `48294250005` confirmed the same active VPS release and connected health. Pre-existing playground specification preserved.
