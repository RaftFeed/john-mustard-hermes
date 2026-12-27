# John sebagai agen otonom penuh (Jarvis)

Status: menunggu persetujuan owner. Belum ada yang diimplementasikan.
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
| Kuasa VPS | Root penuh, disertai backup di luar VPS |
| Berkas beku | Hanya `native/host/PERSONALITY.md` |
| Evolusi diri | Push ke `evolution`, langsung live, rollback otomatis |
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
6. Penerima deploy dan workflow hanya mengenal `main`. Branch `evolution` belum ada.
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

1. John bekerja di clone terpisah pada branch `evolution`, bukan di rilis aktif.
2. Tes lokal lulus, `secret_guard` lulus, `PERSONALITY.md` tidak berubah.
3. Commit dan push ke `evolution`. Push gagal berarti tidak ada deploy.
4. GitHub Actions yang sudah ada mengetes, lalu memanggil penerima di VPS.
   Pemicu deploy dan pemeriksaan penerima dipindah dari `main` ke `evolution`.
5. Deployer membuat snapshot database, menunggu percakapan idle, mengaktifkan
   rilis, memeriksa kesehatan, dan rollback jika gagal.
6. John mengirim hasil ke DM owner: ringkasan, SHA, status tes, dan status live.

Aturan branch: `evolution` adalah satu-satunya branch yang live. Push ke `main`
hanya menjalankan CI. Perubahan manual owner masuk lewat merge ke `evolution`.
Setelah direview, owner memajukan `main` ke `evolution`.

Watchdog: `OnFailure` pada `john-native.service` memanggil salinan milik root di
luar direktori rilis. Jika rilis sehat terakhir juga gagal, watchdog berhenti
setelah satu percobaan dan memberi tahu lewat jalur selain WhatsApp.

Batasnya: health check tidak menangkap bug logika. Rollback kode tidak menarik
pesan terkirim. Pemulihan database adalah langkah manual dari snapshot.

### 5. Tindakan wajib izin

Satu hook `pre_tool_call` milik plugin John mengembalikan `approve` untuk empat
kategori, sehingga Hermes meminta persetujuan owner. Penolakan, timeout, atau
error berarti tidak dijalankan.

| Kategori | Dikenali dari | Batas keras di luar VPS |
|---|---|---|
| Keluar uang | checkout, langganan, pekerjaan berbayar di atas plafon | plafon Modal, batas kredit key ElevenLabs |
| Pesan ke orang lain | tujuan di luar owner dan penerima yang sudah disetujui, termasuk POST langsung ke bridge `:3010` | tidak ada |
| Hapus permanen | hapus database, vault, backup, volume Docker, repo | backup yang tidak bisa dihapus dari VPS |
| Akses dan kredensial | SSH, sudoers, firewall, Tailscale, whitelist, token | proteksi branch `main` |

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

### 7. Video dan media

- Key ElevenLabs: izin text-to-speech saja, dengan batas kredit.
- Modal: environment khusus John dengan budget bulanan.
- Owner membuat kedua key dan mengisinya sendiri ke `.env` owner.
- Alur: naskah, suara, render, `ffprobe`, lalu kirim MP4 ke DM owner.

### 8. Backup

- Harian: snapshot SQLite, knowledge, vault, konfigurasi, dan unit systemd.
  `.env` dan kredensial hanya masuk dalam bentuk terenkripsi.
- Tujuan: object storage dengan versi atau retensi terkunci. Kredensial VPS
  hanya bisa menambah, tidak bisa menghapus.
- Laptop bukan tujuan utama karena John juga punya akses ke sana.
- Backup layanan lain di VPS berada di luar scope ini, padahal root John bisa
  memengaruhinya.
- Uji pemulihan ke direktori sementara wajib lulus sebelum `sudo` dibuka.

## Urutan kerja

1. **Hidupkan Jarvis.** Perbaiki dua tes, prompt, path skill, dan `john-admin`.
   Deploy lewat jalur `main` yang sekarang.
2. **Jaring pengaman.** Backup, uji pemulihan, watchdog, hook izin, tes batas profil.
3. **Kuasa penuh.** Hapus `NoNewPrivileges`, lalu pindahkan deploy ke `evolution`.
4. **Laptop.** Wrapper, log, kill switch, uji pembatasan key.
5. **Media.** Aktif setelah owner mengisi key.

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
8. Backup berhasil dipulihkan, dan VPS tidak dapat menghapus salinannya.
9. Kill switch memutus John dari laptop. Cron dan grup tidak dapat memakainya.
10. Pengingat, briefing, dan format daftar yang ada tetap lulus tesnya.

## Yang dibutuhkan dari owner

- Memilih penyedia backup. Usulan: Cloudflare R2 atau Backblaze B2.
- Membuat key ElevenLabs dan environment Modal, termasuk plafonnya.
- Menjalankan satu skrip admin di laptop untuk kill switch dan key.
- Mengaktifkan proteksi branch `main`. Ketersediaannya untuk repo privat
  bergantung pada paket GitHub.

## Di luar scope

Pesan WA dari nomor pribadi owner, trading, melewati CAPTCHA, pembuatan akun
otomatis, dan perubahan kepribadian.

## Sumber

- Dokumentasi Hermes pada versi terpasang: `user-guide/security.md`,
  `features/hooks.md`, `features/delegation.md`, `features/skills.md`.
- [Konfigurasi OpenSSH Windows](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh-server-configuration)
- [sshd(8)](https://man.openbsd.org/sshd.8)
- [Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh)
- [API key ElevenLabs](https://elevenlabs.io/docs/overview/administration/workspaces/api-keys)
- [Budget Modal](https://modal.com/docs/guide/budgets)
