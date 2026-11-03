# Candidate v1.0.0 — validation

Date: 2026-11-03. Scope: procedural skill in the existing John repository.

## Commands actually run

- `npm test`: exit 0. Node test suite: 301 passed, 0 failed. Extension/module
  self-tests passed. Runner: `ALL RUNNER TESTS PASSED`. Bridge unittest: 11 passed.
- Skill Creator `scripts/quick_validate.py skills/john-delegate-opencode`:
  exit 0, `Skill is valid!`.
- Loot `scripts/scan.mjs skills/john-delegate-opencode` using Node:
  exit 0, `clean: no secrets found`. This is a pattern scan, not proof of no secrets.
- Candidate load with pinned local upstream Hermes environment: import
  `tools.skills_tool`, scope `skill_search_dirs` to repository `skills`, call
  `skill_view('john-delegate-opencode', preprocess=False)`, parse JSON and assert
  no `success: false` and expected skill body present: exit 0,
  `Hermes skill_view: PASS (local candidate, no live install)`.

The full test transcript is local scratch output, not published because existing
test logs include environment/network details. No new executable code was added.
Behavior eval decisions and independent review are in [review.md](review.md).

## Limits and release manifest

- gitleaks unavailable, not run. No live OpenCode/model, authenticated WhatsApp
  delegation, GitHub worker push or deploy test was performed for this candidate.
- Local load does not prove the running John skill store has this skill.
- Candidate destination: existing GitHub repo, existing visibility unchanged,
  branch `codex/john-delegate-opencode`. No new public repository/release/tag.
- v1.0.0 change: add owner-only OpenCode delegation procedure with GitHub history,
  per-change verified commits, push verification, timeout recovery and revert.
- Files: `SKILL.md`, `SPEC.md`, `references/evals.md`, `references/review.md`,
  `references/validation.md` within `skills/john-delegate-opencode/`.
- Standalone README/license/branding are outside this in-repo skill scope; no
  standalone packaging or redistribution license is asserted.
- Activation is a separate step: after manifest approval, install the reviewed
  committed skill into the live John skill store, verify discovery/loading and
  execute a read-only worker smoke test before claiming delegation works from WA.
  Do not restart or deploy production code merely to activate a procedure.
