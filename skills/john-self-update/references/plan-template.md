# Plan template for `john_workflow plan`

Write in the owner's language. Be concrete: a worker with no chat history must
be able to do the job from this text alone. The tool requires all eight
headings (any `#` level), 400 to 12000 characters, and a `scope` argument that
lists the same files as the Berkas section.

```markdown
## Tujuan
One or two sentences: what changes for the owner and why.

## Contoh gagal
The exact current behavior, ideally a real message or output that is wrong.

## Hasil yang diharapkan
The exact behavior after the change, same example, corrected.

## Dipertahankan
Behavior, formats and tests that must not change (locked WhatsApp formats,
frozen files, existing tests, deploy and rollback behavior).

## Berkas
- native/plugins/john/<module>.py: what changes in it
- native/tests/test_<new_name>.py: new regression test (new file name)
- PROJECT_CONTEXT.md, FEATURES.md or docs/...: what is recorded

## Langkah
1. Ordered, small steps a worker can follow.
2. Name the functions and callers to read first.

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
- Paths outside what a worker may change are rejected at once. Do not list
  them, and do not hide them inside a "small" file.
- A config or setting change belongs in the repo source that owns the key, not
  in the live profile.
