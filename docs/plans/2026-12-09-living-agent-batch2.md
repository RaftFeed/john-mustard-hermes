# Living Agent Batch 2

Owner requested continuation after Batch 1. This implements the reflection,
commitment and feedback batch in the audit handoff, using existing native
Python, SQLite and Markdown flows. Email intake remains a separate batch.

## Design

- Interpret naive state timestamps as UTC; preserve newest owner turns within
  transcript limits. Refresh managed contact/fact mirrors only when unchanged
  since their last generated content; preserve unknown/manual Markdown.
- Owner pre-dispatch learning captures contextual URLs only. Extract corrections,
  preferences and explicit work commitments during nightly reflection, grounded
  in indexed owner user turns and validated before persistence. Keep direct
  helper compatibility and isolated non-owner preference handling.
- Protect open commitments from history eviction and expose stale commitments.
  Generate skill drafts/frozen-core proposals during weekly review; include
  scoped completed-task telemetry and decaying WA rejection/undo calibration.
- Deliver the previous week's review through ordinary Monday heartbeat with a
  separate weekly claim. Preserve unknown-send protection and Batch 1 urgent
  behavior; no new scheduler, dependency or frozen-file edits.

## Verification and delivery

1. Read histories/callers; reproduce issues in new isolated regression tests.
2. Implement each fix with existing interfaces and unchanged test assertions.
3. Run affected native suites and `npm test`; review source/claims/privacy.
4. Update `PROJECT_CONTEXT.md`, including restoring damaged Unicode symbols.
5. Commit task-owned paths, push main, check automatic CI/VPS deployment.

Existing direct-helper tests remain valid. Legacy daily proposal fields are
accepted only as Sunday weekly-review seed suggestions; daily prompts no longer
request them. Completed todos have no universal completion timestamp, so report
available scoped state honestly rather than claiming an invented weekly total.

Verification: 197 isolated native tests passed, including 39 new regressions;
independent review approved after replay, starvation, question-learning and idle
token cases were fixed. `npm test`: 31 passed/1 skipped. Existing assertions and
frozen files are untouched. Live reflection/Monday receipt needs runtime acceptance.
