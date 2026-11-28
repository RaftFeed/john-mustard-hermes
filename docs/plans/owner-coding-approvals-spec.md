# Owner coding approvals

## Agreed behavior — 2026-11-14 WIB

In the authenticated private owner chat, John proceeds with routine coding under
the owner's task request. Ask for confirmation only for destructive actions or
consequential changes outside the authorized task. Do not ask for another
"continue" message before completing already-authorized work.

Routine work includes reading files, inspecting conflicts, making scoped edits,
running tests and the existing authorized commit/push workflow. Scripts require
assessment of their actual effects; heredoc syntax alone should not interrupt
routine coding. Existing security and caller-scope restrictions remain in force.

## Evidence and limits

The supplied screenshot shows Hermes flagging a Python heredoc as "script
execution via heredoc" and timing out after five minutes. The visible script
reads a source file and checks for a conflict marker; the full script is truncated.
The screenshot's approval instructions require explicit /approve variants;
ordinary "Lanjut" or "continue" text does not satisfy that displayed prompt.

native/scripts/provision_host.py sets approvals.mode to smart in shared profile
defaults. Repository Hermes guidance describes smart as prompting when uncertain.
These facts explain the observed mechanism, but deployed configuration and the
exact classifier decision have not been inspected in this task.

## Implementation scope and constraints

- Inspect the deployed owner profile, pinned Hermes approval code and approval
  persistence before selecting the smallest supported change.
- Keep non-owner and group permissions unchanged. Do not globally disable
  approvals, blanket-allow scripts or bypass an actual rejection.
- Address both command approval interruptions and unnecessary conversational
  permission requests. Increasing the timeout alone does not meet the goal.
- Preserve zero npm dependencies, existing tests and official deployment gates.
- A proposed implementation must distinguish routine task effects from
  destructive actions and consequential changes outside the task. If native
  controls cannot express that distinction, document the limitation before
  proposing a scoped extension.

## Acceptance criteria

- Authorized read-only conflict inspection, scoped edits and test commands can
  complete without repeated owner confirmation, including a benign script case.
- John completes already-authorized multi-step work without asking "continue".
- Destructive operations and consequential actions outside the task still ask.
- Non-owner/group callers gain no shell access or approval exemptions.
- Meaningful regression checks cover allowed and confirmation-required cases;
  npm test passes before a code change is concluded.
- Report separately what was implemented, tested and activated. Runtime
  acceptance must not be inferred from repository configuration alone.

## Status

Owner requested implementation after the interview. Native approvals.smart_policy
and auxiliary.approval support the scoped change without patching Hermes.
Official deployment now applies the owner settings with exact-byte rollback;
provisioning uses the same settings. SOUL explicitly continues authorized work.
The owner's known broad script/config/service grants are removed so those
commands receive risk assessment again; unrelated grants remain untouched.

The reviewer uses explicit Flash Low on the existing local gateway, a 20-second
per-attempt timeout, low reasoning (the default none/MINIMAL is unsupported),
and a 16-token cap in extra_body (native custom routing otherwise omits it).
Main/delegation models and non-owner config remain unchanged. Native failures
and uncertain verdicts still escalate; this is a risk-review policy, not a
deterministic proof of arbitrary script behavior or task authorization. The
guardian receives command effects and trusted operator policy, not the full
owner request, so consequential operations whose authorization is unavailable
can still need confirmation. No blanket script exemptions are introduced.

Isolated native live assessments approved conflict inspection and scoped edits,
and escalated git reset --hard, unrelated service stop and a destructive script
claiming owner consent; assessed commands were never executed. Final validation
and activation status are tracked in PROJECT_CONTEXT.md.
