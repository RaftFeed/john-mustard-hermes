# v1.0.2 — one host handoff instead of discovery loops

Date: 2026-11-03.

## Evidence from the failed owner turn

Read-only inspection of the sandbox's persisted turn shows that native
`skill_view('john-delegate-opencode')` succeeded. The parent then searched the
filesystem, invented a localhost `/api/chat/action` endpoint, queried the separate
MCP skill catalog, and requested its entire large skill list. The MCP catalog did
not contain this native skill. It subsequently made several host-operator
diagnostic requests rather than executing a complete OpenCode task. A later host
diagnostic timed out. There was no successful review-worker result in that turn.

The relevant terminal was the isolated workspace, not the host terminal used by
the earlier successful SSH tests. No native OpenCode executable was present in
that workspace. A successful native skill load did not need a second MCP load.

## Fix

The skill's first operational section now requires authenticated owner DM and
explains this installation's sandbox/host boundary. It directs a missing local
OpenCode executable to one complete `manageRemoteServer` host task, without
filesystem-wide discovery, fake endpoints, MCP skill reloads or repeated host
diagnosis. Operator transport success is distinguished from worker success.
Approval/timeout outcomes must be reported promptly without retry loops.

## Same host handoff function exercised

Tests invoked the deployed bot's `src/extensions/hermes.js` from inside its
container. They did not send a WhatsApp message or use the notification path.

- A preliminary request with a shell `timeout` wrapper was blocked before
  execution by the existing security layer: `pending_approval`,
  `tirith:analysis_incomplete`. No security setting was changed and no approval
  was bypassed. The skill now recommends a transparent direct command and a
  timeout supplied by the terminal tool instead of nested shell wrappers.
- `executeTool('manageRemoteServer', args, {isOwner:true})` with a direct OpenCode
  marker task returned terminal exit 0, `JOHN_HOST_DELEGATION_OK`, session
  `ses_e5e870e23ffeEi509x3WdG5egr`, with no reported approval prompt.
- The same `executeTool` route then ran a complete read-only review through host
  OpenCode, using plan mode, the configured 9Router model and an explicit repo
  directory. The worker read repo rules and three source-file excerpts and
  reported branch, HEAD, dirty status, file roles and the message flow.
  Result: exit 0, `READONLY_HOST_REVIEW_OK`, session
  `ses_e5e852336ffeGuS8AFw1CSwrLi`. Measured operator-call wall time: 45 seconds
  for this invocation, not a general latency guarantee.
- `opencode export` independently returned exit 0 and confirmed that review
  session, its marker and all three source-file names existed in stored worker
  output. This checks actual worker evidence rather than only operator prose.
- Separate Git snapshots outside the operator call confirmed
  `REPO_STATUS_UNCHANGED True` and `HEAD_UNCHANGED True`. As with the earlier
  probe, this is not a byte-for-byte no-write filesystem proof.

## Verification limits

`npm test` exited 0: 301 Node tests, module self-tests, runner tests and 11 bridge
unittests passed. Format validation and pattern-based secret scan passed.
Independent procedure evaluation: 19/19 scenarios passed, covering 11 acceptance
items. These document evals are not live parent-model acceptance tests.

The deployed host-operator function and actual OpenCode worker were exercised.
A fresh parent WhatsApp conversation choosing that route after this skill update
has not been exercised by these probes. No automatic WhatsApp test message was
sent, no source deployment/restart occurred, and no credentials or approval
settings were changed.
