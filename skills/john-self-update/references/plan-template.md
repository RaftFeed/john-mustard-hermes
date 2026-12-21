# Plan template for `john_workflow plan`

Write in the owner's language. Be concrete: a worker with no chat history must
be able to do the job from this text alone. The tool requires all eight
headings (any `#` level), 400 to 12000 characters, and a `scope` argument that
lists the same files as the Berkas section.

```markdown
## Tujuan
One or two sentences: what changes for the owner and why.

## Contoh gagal
Cite concrete code-read evidence (`file:line` or symbol name + observed current
behavior) plus the exact real message or output that is wrong. Never guess.

## Hasil yang diharapkan
The exact behavior after the change, same example, corrected.

## Dipertahankan
Behavior, formats and tests that must not change (locked WhatsApp formats,
frozen files, existing tests, deploy and rollback behavior).

## Berkas
- native/plugins/john/<module>.py: what changes in it
- native/tests/test_<new_name>.py: new regression test (or existing test only if explicitly updating an intentionally changed assertion — triggers Tier 2 `setujui`)
- PROJECT_CONTEXT.md, FEATURES.md or docs/...: what is recorded

## Langkah
1. Ordered, small steps a worker can follow, citing exact `file:line` or symbol names verified during intake.
2. Name the functions, callers, and `git log -n 5 -p` history to read first.

## Tes penerimaan
- Each new test, what it asserts, and why it fails on the baseline.
- Existing suites that must still pass.

## Risiko
What could go wrong, what is not tested live (WhatsApp delivery, model
behavior), and how a bad deploy is rolled back.
```

Rules:

- `scope` and Berkas must match. A changed file that is not in `scope` sends the
  candidate back to the owner for `setujui`.
- Tier 2 paths (`tools.py`, `schemas.py`, `store.py`, non-router/non-self-update
  `skills/*`, `native/personal_wa/*`, `native/model_tiers.json`,
  `native/scripts/bridge_resilience.py`, and existing test files) are allowed in
  `scope` but always wait for `setujui <task_id> <sha12>` after verification.
- Hard-blocked paths are rejected at once. Do not list them, and do not hide
  them inside a "small" file.
- A config or setting change belongs in the repo source that owns the key, not
  in the live profile.
