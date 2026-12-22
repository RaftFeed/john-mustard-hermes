---
name: john-delegate-opencode
description: Compatibility redirect for coding delegation. Routes all authenticated owner coding tasks to john-coding-router and john_workflow async jobs (Codex/Agy sandboxed workers).
metadata:
  version: 3.0.0
---

# Delegasi Coding Worker (Redirect)

Skill ini dipertahankan untuk kompatibilitas jalur deploy. Untuk semua tugas
coding dari DM owner terautentikasi, gunakan **`john-coding-router`** dan tool
**`john_workflow`**:

- **Repo John (`john-mustard-hermes`):** `john-self-update` lewat `john_workflow`
  (`repo_mode='john_self'`, `plan` + `acc`/`setujui`).
- **Repo VPS lain yang diizinkan:** `john-coding-router` Route B lewat
  `john_workflow` (`repo_mode='vps_repo'`, `repo_path`, opsional `test_cmd`,
  `engine='codex'|'agy'`, dan `judge=true` hanya bila diminta eksplisit).

Jangan menjalankan worker blocking foreground di shell chat atau mengedit repo
John secara langsung di luar supervisor `john_workflow`.
