# John OpenCode delegation: activation evidence

Date: 2026-11-03. Owner approved the five-file v1.0.0 manifest before installation.

## Source and installation

Source commit: `865e93872961bd79f8a000fe49c839c37082d2a2` in the existing John
GitHub repository, branch `codex/john-delegate-opencode`.

The five committed files under `skills/john-delegate-opencode/` were read using
`git show` at that exact SHA and copied to the live host Hermes skill store and
the persistent agent-workspace skill store. Installation refused differing
existing content. Skill files are mode 0600 and owned by the runtime user.
No production source checkout, credential, provider setting, service, or container
configuration was changed. No service restart was required for the load probes.

Both installed SKILL.md files have SHA-256:
`53f9ac526d575071bf6e055e6093074b419c5a783ff9f3799827513cb2d498a6`.

## Executed checks

- Host: the active Hermes interpreter/bootstrap called normal
  `skills_tool.skill_view('john-delegate-opencode', preprocess=False)` discovery.
  JSON result was successful and contained the failed-push deployment guard.
  Result: `HOST_SKILL_DISCOVERY_AND_LOAD_OK`, exit 0.
- Workspace: the container's installed Hermes loader loaded the installed skill
  with search roots explicitly scoped to its persistent `/skills` store.
  Result: `WORKSPACE_SKILL_LOAD_OK`, exit 0. This validates parsing/loading,
  not the configuration of a particular WhatsApp turn's discovery roots.
- 9Router: a chat-completions request using the existing OpenCode provider
  configuration and `ag/claude-sonnet-4-6` returned HTTP 200 and the exact
  requested `ROUTER_SMOKE_OK` text. Credentials were not printed or changed.
- OpenCode 1.19.3: `opencode run --pure --print-logs --log-level INFO --model
  9router/ag/claude-sonnet-4-6 --format json` with a no-tools marker prompt
  returned exit 0 and a text event containing exactly `OPENCODE_9ROUTER_OK`.
  The request used the configured 9Router provider. This was a text-response
  smoke test, not a code-editing, tool-execution or repository-access test.
- `npm test`: exit 0, Node 301 passed / 0 failed, module self-tests passed,
  runner `ALL RUNNER TESTS PASSED`, bridge unittest 11 passed.

SSH connection attempts were intermittent; failed connects occurred before
remote execution. One earlier CLI attempt produced no output and did not prove
success. The subsequent bounded diagnostic invocation above independently
produced the successful marker. No production task was retried.

## Remaining boundaries

No WhatsApp message was sent, no real owner task was delegated through the bot,
and no worker GitHub write, merge, deployment or rollback was exercised.
There is no new host-access tool or credential grant. John must use an already
authorized host operator route when the sandbox cannot reach host OpenCode.
Actual delegation must follow the skill's preflight checks and report a missing
route or GitHub permission rather than bypass it.

The source skill remains pinned to its approved commit. This document adds the
activation record; it does not claim a change to the independent candidate review.
