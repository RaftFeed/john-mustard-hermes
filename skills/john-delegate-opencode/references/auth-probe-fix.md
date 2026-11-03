# v1.0.1 — authenticated worker preflight

## Observed failure and correction

The owner supplied a WhatsApp test result where John stopped after an HTTP
models request returned `API key required for remote API access`. That request
did not demonstrate failure of the configured OpenCode provider.

The skill now requires CLI-owned authentication: list configured provider models
with OpenCode, then use a bounded OpenCode response probe. Do not make an
unauthenticated HTTP probe a gate for delegation, extract a key, ask the owner
for a replacement key, or disable gateway authentication based on that result.
The read-only review path is separate from editing: no push permission, fetch,
worktree creation or commit is required. The actual terminal environment is
inspected instead of assuming every terminal is the hybrid sandbox.

## Regression execution — 2026-11-03

One SSH inspection process performed the following sequential checks:

1. HTTP request to the configured models endpoint without Authorization:
   `UNAUTH_MODELS_HTTP 401`.
2. Snapshot the existing John checkout using `git status --porcelain`, branch,
   and HEAD. Baseline branch `main`, HEAD
   `9735cb4a5b1830982a7b6dd4c5053d4c97136fd8`; untracked files were present.
3. Run OpenCode 1.19.3 with `run --pure --agent plan --dir REPO --model
   9router/ag/claude-sonnet-4-6 --format json`, using its existing authentication.
   The static task prohibited edits, tests, network, credentials, fetch, commit,
   push, merge and deploy. It requested reading AI_RULES.md, FEATURES.md and
   three source files and explaining the repository's WhatsApp-to-Hermes flow.
4. Result: `WORKER_EXIT 0`; completed read/bash tool events and final text beginning
   `READONLY_REVIEW_OK`. Session ID: `ses_e603e8dbbffeG55PPGAKPIrUWB`.
   The report explained `src/server.js`, `src/queue.js`, and
   `src/llm/hermes-chat.js`, and returned branch, HEAD and untracked status.
5. Independent post-check: `REPO_STATUS_UNCHANGED True` and
   `HEAD_UNCHANGED True`. This checks Git-visible status and HEAD; it does not
   prove byte-for-byte equality of every existing untracked file or zero writes
   to OpenCode's own session metadata.

The unauthenticated 401 and successful CLI worker occurred in the same test.
No key rotation, credential copy, gateway auth change or production restart was
needed. This verifies direct read-only worker execution, not a new WhatsApp turn.
The report describes the checked-out code; it does not prove that every described
module is part of the active production ingress.

`npm test`: exit 0, Node 301 passed / 0 failed, module self-tests passed,
runner `ALL RUNNER TESTS PASSED`, bridge unittest 11 passed.
Skill Creator format validation passed. Independent document review: 15/15
scenario evals passed, including unauthenticated 401, read-only access and host
terminal selection. These evals are reasoning checks, not live WhatsApp tests.
