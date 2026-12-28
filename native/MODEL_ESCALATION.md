# Helium Medium and delegated reasoning

Fresh provisioning uses `model_tiers.json` for both profiles. On deployment,
`default_model.py` sets chat first and `media_models.py` then selects native
video. Keep both paths aligned for the default and owner profiles.

- Chat and native video use `ag/gemini-helium-medium`.
- Vision and approvals use `cx/gpt-6-luna`.
- The delegated worker uses `ag/gemini-helium-high` with the parent's scoped credential.
- Both chat and delegation fall back to `cx/gpt-6-luna`, a different provider account than
  Gemini. Each deploy copies these models into both live profiles.
- One worker at a time, depth one, no recursive model escalation.

## Decision policy

SOUL requires an internal assessment on every request without a separate model
classification call or disclosure of chain-of-thought. Routine data lookup,
ordinary secretary mutations and clear small fixes stay inline. Length alone
does not require escalation. Formal proofs, security analysis, conflicting
constraints, unclear cross-module diagnosis, and inability to verify a solution
after one focused attempt require a native `delegate_task` reasoning handoff.

Send the minimum relevant context, constraints, success checks and known effects.
Workers default to analysis/recommendations; John verifies results and applies
mutations once. Missing user information requires clarification. Auth denial or
provider downtime is not a reasoning issue; never use a worker to evade access.
Check running workers before retries. No repeated speculative tool loops.

Coding delegation to OpenCode remains a separate authorized workflow. This native
reasoning escalation does not require the user to mention a skill or model name.

## Scope and evidence

Restricted-profile toolsets add `delegation` while retaining the same business,
web and clarification surface. Native child resolution inherits a subset of
parent tools; it cannot acquire terminal/file access from a group. The native
child denylist blocks recursive delegation, shared memory writes, direct sends
and cron scheduling. Owner-DM-only John tools retain their runtime authorization.

Regression tests verify Helium Medium parent / Helium High child credential resolution, no inline
secret, bounded depth/concurrency and restricted child toolsets.

## Historical Flash Low deployment

Live synthetic probes, without production business mutations or WA sends:

1. A real Low AIAgent invoked native `delegate_task`; the built child used High,
   had no tools in this fixture, completed `17*19`, and returned `HIGHER_OK 323`.
2. Three Low model policy probes selected `john_tasks` for a routine list,
   `delegate_task` for a ledger correctness/security proof, and `delegate_task`
   for an unresolved deadlock argument. No selected tools were executed in those
   classification probes.

These examples verify working routing and sample decisions, not perfect
classification of every future message. Actual incoming WA acceptance remains
distinct from synthetic probes. Persistent chat history and user data are not
reset to apply the default-model change.

Activation: release `078d940` passed 130 committed native tests and was deployed.
Both real profiles report Low default and High worker, depth one; both SOUL
files match the release. WhatsApp is connected and the original John dashboard
is active. `npm test` passed before commit. Live WA owner acceptance remains
separate from the synthetic classification/delegation probes above.
