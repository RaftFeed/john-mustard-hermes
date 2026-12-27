# John sebagai agen otonom penuh (Jarvis)

Status: keputusan desain lengkap. Belum ada yang diimplementasikan.
Tanggal: 2026-12-27.
Setelah disetujui, dokumen ini menggantikan `john-autonomy-spec.md` dan
`john-self-update-spec.md` pada poin yang bertentangan.

## Tujuan

John mengerjakan apa pun yang diminta owner lewat DM: scraping, proyek coding,
berkas, video, administrasi VPS, kerja di laptop, dan mengubah dirinya sendiri.
Kerusakan boleh terjadi selama perubahannya ada di GitHub dan bisa dipulihkan.

## Keputusan owner

| Topik | Keputusan |
|---|---|
| Kuasa VPS | Root penuh. Backup luar ditunda sampai owner punya host sendiri |
| Berkas beku | Hanya `native/host/PERSONALITY.md` |
| Evolusi diri | `main` satu-satunya versi live, tanpa menunggu review, rollback otomatis |
| Coding | Otomatis delegate untuk pekerjaan substansial atau saat diminta |
| ElevenLabs dan Modal | Hanya contoh kemampuan, bukan syarat |
| Laptop | SSH tetap memakai akun `rafid` |
| Wajib izin | Keluar uang, pesan ke orang lain, hapus data permanen, ubah akses atau kredensial |

## Kondisi yang ditemukan

1. Deploy `3129eb0` gagal di CI. Yang live `2dc7385`. Penyebabnya dua tes yang
   masih mengusulkan perubahan inti pada berkas yang tidak lagi beku:
   `test_heartbeat` (`test_ambient_infra_deploy_commitments_and_evolution_sensors`)
   dan `test_knowledge` (`test_evolution_summary_injected_only_when_enabled`).
2. `/usr/local/bin/john-admin` dan `/etc/john-native/frozen` masih versi enam
   berkas dan dijalankan sebagai `ExecStartPre`. Selama acuan `SOUL.md` ada,
   deployer memasang `SOUL.md` lama ke profil owner.
3. `OWNER_SOUL.md` korup: nama tool kehilangan huruf awal karena escape
   PowerShell. Berkas dan skill `john-jarvis-ops` menunjuk `~/.hermes/skills/`,
   padahal home aktif adalah `~/.local/share/john-native/home/profiles/owner`.
4. Watchdog tidak terhubung: tidak ada `OnFailure` di unit mana pun dan unitnya
   belum terpasang. Skripnya juga dibaca dari rilis yang mungkin sedang rusak.
5. `NoNewPrivileges=true` memblokir `sudo`. Approval owner sudah `off`.
6. Penerima deploy dan workflow hanya mengenal `main`, sedangkan `3129eb0`
   mengarahkan hasil kerja John ke `evolution`, yang tidak pernah di-deploy.
   Jalur lama `john_workflow` ke `main` sudah pernah berhasil sampai live.
7. Tidak ditemukan jadwal backup John di crontab atau timer pengguna.
8. Key ElevenLabs dan Modal belum ada di `.env` owner.
9. SSH laptop aktif sebagai `rafid`, anggota Administrators. Firewall hanya
   menerima IP Tailscale VPS. Broker, audit, dan kill switch belum terpasang.
   Status elevated pada sesi SSH belum diuji.

## Pendekatan yang dipertimbangkan

- **A. Hermes bawaan + pagar tipis (dipilih).** Pakai tool, delegation, skill,
  MCP, dan hook resmi Hermes. Kode John hanya menambah identitas, sekretaris,
  pagar, dan jalur rilis.
- **B. Perluas `john_workflow`.** Pagarnya sudah ada, tetapi antrean dan
  supervisornya adalah sumber macet yang dikeluhkan. Tetap ada sebagai opsi
  untuk pekerjaan latar belakang, bukan jalur wajib.
- **C. Pasang ulang Hermes polos.** Paling bersih, tetapi pengingat, identitas
  WA, memori, dan aturan grup harus dibangun lagi.

## Desain

### 1. Batas kepercayaan

- Kuasa penuh hanya untuk DM owner yang terautentikasi. Grup, keluarga, dan
  non-owner tetap memakai toolset default: `john, web, clarify, vision, image_gen`.
- Kedua profil berjalan dalam satu proses. Setelah `sudo` dibuka, pembatasan
  toolset default menjadi batas utama. Wajib ada tes bahwa profil default tidak
  memperoleh `terminal`, `file`, `code_execution`, `delegation`, atau `cronjob`.
- Isi web, email, dokumen, dan pesan kutipan adalah data, bukan perintah.

### 2. VPS

- Hapus `NoNewPrivileges` dari `john-native.service`. Pertahankan pada
  dashboard dan listener WA pribadi.
- Perbarui `john-admin` dan acuan root agar hanya mengunci `PERSONALITY.md`.
  Pemeriksaan profil owner memakai `OWNER_SOUL.md`.
- Aktifkan pengaturan dari `3129eb0`: delegation 3 anak kedalaman 2, timeout
  terminal 300 detik, compression, dan batas memori baru.
- Proyek John berada di `~/projects/`. Layanan lain (Coolify, 9router,
  Minecraft) hanya disentuh jika diminta owner.

### 3. Prompt dan skill

- Perbaiki `OWNER_SOUL.md` dan path skill. Tambahkan tes yang menolak karakter
  kontrol di `native/host/*.md` dan `skills/john-*/SKILL.md`.
- Bagian kepribadian tetap sama isinya dengan `PERSONALITY.md`.
- Skill buatan John ditulis lewat `skill_manage`, lalu disalin ke repo.
- `john-secretary` dimuat saat dibutuhkan. Format pengingat dan daftar yang ada
  tidak berubah oleh pekerjaan ini.

### 4. Evolusi diri

`main` adalah satu-satunya versi live, untuk perubahan John maupun coding manual
owner di laptop.

1. John mendelegasikan perubahan repo lewat `john_workflow`. Worker bekerja di
   clone terisolasi dari `main` terbaru.
2. Seluruh tes dijalankan di VPS, lalu John mengaudit diff. Gagal berarti
   `main` tidak tersentuh.
3. `secret_guard` lulus dan `PERSONALITY.md` tidak berubah.
4. Supervisor push biasa ke `main`. Force-push tidak pernah dipakai.
5. GitHub Actions mengetes lagi dan memanggil penerima di VPS. Deployer
   mengaktifkan rilis, memeriksa kesehatan, dan rollback jika gagal.
6. Deployer mengirim hasilnya ke DM owner.

Kandidat tidak di-push sebagai branch sementara ke GitHub. Tes di VPS lebih
lengkap daripada CI, dan jalur ini sudah terbukti.

Jika owner push ke `main` saat John bekerja, kandidat di-rebase ke `main` baru,
lalu dites dan diaudit ulang, paling banyak dua kali. Konflik dilaporkan ke owner,
kecuali di `PROJECT_CONTEXT.md`, yang memakai isi `main`.

Perlindungan fitur lama: setiap perubahan kode wajib membawa tes baru, dan tes
lama tidak boleh dilemahkan. Supervisor menolak pelanggarannya
dan mengembalikan tugas ke worker. Membuang perilaku lama butuh rencana manual
yang kamu setujui.

Pembagian kerja coding:

| Permintaan | Tindakan John |
|---|---|
| "delegate", atau menyebut Codex, agy, opencode | Selalu delegate |
| Fitur, bugfix, refactor, proyek baru, semua perubahan repo John | Otomatis delegate, lalu diaudit |
| Skrip sekali pakai, scraping, perintah kecil | Langsung dikerjakan |

Skill dari `skill_manage` aktif seketika di profil dan harus disalin ke repo.

Watchdog: `OnFailure` pada `john-native.service` memanggil salinan milik root di
luar direktori rilis. Jika rilis sehat terakhir juga gagal, watchdog berhenti
setelah satu percobaan.

Batasnya: tes hanya melindungi perilaku yang punya tes. Health check tidak
menangkap bug logika. Rollback kode tidak menarik pesan terkirim atau
memulihkan data.

### 5. Tindakan wajib izin

Satu hook `pre_tool_call` milik plugin John mengembalikan `approve` untuk empat
kategori, sehingga Hermes meminta persetujuan owner. Penolakan, timeout, atau
error berarti tidak dijalankan.

| Kategori | Dikenali dari | Batas keras di luar VPS |
|---|---|---|
| Keluar uang | checkout, langganan, pekerjaan berbayar di atas plafon | plafon di akun penyedia |
| Pesan ke orang lain | tujuan di luar owner dan penerima yang sudah disetujui, termasuk POST langsung ke bridge `:3010` | tidak ada |
| Hapus permanen | hapus database, vault, backup, volume Docker, repo | belum ada sampai backup luar tersedia |
| Akses dan kredensial | SSH, sudoers, firewall, Tailscale, whitelist, token | tidak ada |

- Pengingat, briefing, dan balasan rutin yang sudah dikonfigurasi tidak meminta
  izin ulang. Penerima Threads referral yang ada dianggap sudah disetujui.
- `approvals.deny` memblokir force-push ke GitHub.
- Perlu diuji dulu: apakah directive `approve` tetap meminta izin saat
  `approvals.mode: off`. Jika tidak, hook memakai `block` dan antrean izin John.
- Hook mencegah kesalahan, bukan agen yang sengaja mengelak. Root dapat
  menyamarkan perintah atau mengubah hook. Kolom batas keras adalah
  pengaman sebenarnya.

### 6. Laptop

Pelajaran dari arsitektur skill `brain`: data lokal menjadi sumber utama, hasil
recall berlabel tidak tepercaya, keluaran dibatasi, ada penanda file untuk
mematikan fitur, dan versi lama disimpan sebelum ditimpa.

- Transport: OpenSSH melalui Tailscale, key ed25519 khusus, tanpa password.
  Server Tailscale SSH tidak mendukung Windows sebagai tujuan.
- John memakai satu wrapper `laptop` di VPS. Hook memblokir akses laptop dari
  cron, grup, non-owner, dan subagen tanpa asal DM owner.
- Wrapper mencatat waktu, perintah, dan exit code di VPS dan laptop, serta
  menyamarkan rahasia pada keluaran.
- Kill switch: skrip di laptop yang menghentikan `sshd` dan menonaktifkan rule
  firewall. Setelah aktif, John tidak punya jalur untuk membukanya lagi.
- Key ditambah `restrict` dan `from="100.80.90.77"`. Dukungan opsi ini di
  Windows harus diuji. Firewall yang ada tetap menjadi batas utama.
- Brain di laptop hanya dibaca lewat `brain.py recall`. John tidak menulis ke
  sana.
- Bridge HTTP dan broker dari `3129eb0` tidak dipasang. Dua jalur akses berarti
  dua hal yang harus diamankan. Kodenya dihapus setelah wrapper terbukti.

Risiko yang diterima owner: kompromi VPS atau John yang tertipu berarti akses ke
seluruh akun `rafid`, termasuk sesi login dan kemungkinan hak admin. Log dan kill
switch melacak dan memutus akses, bukan mencegah.

### 7. Layanan baru

Tidak ada layanan berbayar yang wajib. Saat owner meminta kemampuan baru, John
memasang tool atau MCP, menulis skill, dan menyebut key yang dibutuhkan. Owner
mengisi key sendiri ke `.env`, dengan plafon di akun penyedia.

### 8. Data

- GitHub menyimpan kode dan skill. Database, chat, dan `.env` tidak masuk Git.
- Snapshot lokal dibuat sebelum setiap deploy memakai `native/scripts/backup.py`.
  Simpan tujuh terakhir. Uji pemulihan ke direktori sementara wajib lulus
  sebelum `sudo` dibuka.
- Risiko yang diterima: snapshot lokal hilang jika VPS hilang atau dihapus oleh
  proses root, termasuk John.

## Urutan kerja

1. **Hidupkan Jarvis.** Tes, prompt, routing coding, jalur `main`, `john-admin`.
   Rencana: `docs/superpowers/plans/2026-12-27-john-jarvis-phase-1.md`.
2. **Jaring pengaman dan kuasa penuh.** Snapshot, watchdog, hook izin, tes batas
   profil, sinkronisasi skill ke repo, lalu hapus `NoNewPrivileges`.
3. **Laptop.** Wrapper, log, kill switch, uji pembatasan key.

Dua tes pada langkah 1 mengubah perilaku yang sudah diputuskan owner. Tes
diarahkan ke `PERSONALITY.md`, bukan dihapus atau dilonggarkan.

## Kriteria penerimaan

1. SHA live sama dengan SHA di GitHub, dan prompt owner memuat nama tool yang utuh.
2. Dari DM owner, `sudo -n true` berhasil. Dari grup dan non-owner, terminal
   tidak tersedia.
3. John menambah fitur kecil lewat DM sampai live tanpa bantuan operator.
4. Rilis yang sengaja dirusak kembali ke versi sehat tanpa campur tangan.
5. Rilis dengan push gagal tidak pernah aktif.
6. Setiap kategori wajib izin meminta persetujuan, dan timeout berarti batal.
7. Perubahan pada `PERSONALITY.md` ditolak di hook, push, dan deploy.
8. Snapshot lokal berhasil dipulihkan ke direktori sementara.
9. Kill switch memutus John dari laptop. Cron dan grup tidak dapat memakainya.
10. Pengingat, briefing, dan format daftar yang ada tetap lulus tesnya.

## Yang dibutuhkan dari owner

- Menjalankan satu skrip admin di laptop pada tahap 3.
- Backup luar VPS saat host sendiri sudah siap.

## Di luar scope

Pesan WA dari nomor pribadi owner, trading, melewati CAPTCHA, pembuatan akun
otomatis, dan perubahan kepribadian.

## Sumber

- Dokumentasi Hermes pada versi terpasang: `user-guide/security.md`,
  `features/hooks.md`, `features/delegation.md`, `features/skills.md`.
- [Konfigurasi OpenSSH Windows](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh-server-configuration)
- [sshd(8)](https://man.openbsd.org/sshd.8)
- [Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh)
