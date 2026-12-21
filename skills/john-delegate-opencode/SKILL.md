---
name: john-delegate-opencode
description: Pointer skill for coding delegation. Routes John self-updates strictly to john-self-update and external VPS coding to john-coding-router (Codex/Agy default, OpenCode only if explicitly requested).
metadata:
  version: 2.0.0
---

# Delegasi Coding Worker

## Perubahan John (`john-mustard-hermes`)

Gunakan skill `john-coding-router` lalu `john-self-update` dan
[alur penerbitan John](references/native-deployment.md).

- Hanya DM owner terautentikasi yang boleh meminta perubahan John.
- Selalu mulai dari `john_workflow status`, baca kode/aturan repo, lalu
  `john_workflow plan`.
- Jangan menjalankan worker sendiri di luar supervisor, mengedit John atau
  `hermes-source` langsung lewat Hermes, memakai `sed` pada `config.yaml`
  terkelola, push langsung ke `main`, atau menjalankan `deploy_host.py` manual.

## Proyek Lain di VPS (Di Luar Repo John)

Gunakan `john-coding-router` Route B: delegasikan ke CLI resmi `codex exec`
(`gpt-6.3-astra` medium, default) atau `agy` (`gemini-helium-high`, bila
diminta) dengan panduan `native/worker_skills/`.

Hanya gunakan OpenCode (`~/.local/bin/opencode`) jika owner secara eksplisit
meminta OpenCode untuk proyek eksternal:

1. Cek `git status --short`, branch, remote, dan base SHA terlebih dahulu.
2. Tulis kontrak tugas ke file prompt privat di luar Git (jangan interpolasi
   teks WA ke shell) dan jalankan `opencode run --pure --dir <REPO> --model <MODEL> --format json --file <PROMPT_FILE>`.
3. Verifikasi `git diff`, hasil tes nyata (exit code), dan status remote
   sebelum melapor. Jangan percaya teks "done" worker tanpa bukti.
4. Jangan ubah credential, izin, atau deploy tanpa instruksi eksplisit owner.
