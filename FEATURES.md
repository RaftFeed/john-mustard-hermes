# Peta Fitur & Kontrak Sistem (John Mustard)

## Google Calendar pribadi owner

Sinkronisasi dua arah Todo berdeadline dan Acara memakai satu kalender **John Mustard**.
Fitur ini nonaktif secara default. Reminder mandiri perlu diaktifkan terpisah.
Cron native menjalankan `john.calendar.sync` setiap lima menit. Perubahan dari
Google memakai rekonsiliasi pengingat yang sama dengan tool John. Konflik pada
field yang sama menahan item sampai owner memilih versi. Kredensial Sheets tetap terpisah.
Lihat [setup, klasifikasi dan pemulihan](native/SECRETARY_FLOW.md#google-calendar-owner).

## Kirim WhatsApp lintas chat

`john_send_wa` menerima satu nomor, nama kontak persis (abaikan kapital dan
spasi berlebih), atau JID grup `@g.us` dari owner terverifikasi.
Di grup hanya `send` yang tersedia. Lord Rafid dapat menyebut tujuan dan isi
dengan bahasa sehari-hari, termasuk saat membalas anggota. Misalnya, balas
vCard asli dengan "John kirim ke wa nenek : Selamat ulang tahun...". Bridge
harus membuktikan satu nomor valid. Teks tiruan dan kartu multi-nomor ditolak.
Untuk menyetujui draft, balas tegas pada pesan John dalam lima menit di grup
yang sama. ID dan teks harus cocok dengan bukti pengiriman.
Hermes memeriksa niat baru dan kecocokan tujuan serta isi tanpa alat, daftar
kontak atau riwayat chat. Jika ambigu, gagal, atau melewati batas waktu,
pengiriman berhenti. Grup hanya menerima status.
Backend owner mengirim langsung bila `john_permission_gate.pesan` bernilai
`false` dan instruksi terbukti. Selain itu konfirmasi hanya lewat DM owner,
termasuk jika konfigurasi tidak valid. Di DM, `prepare` hanya membuat draft.
Saat `pesan: false`, perintah jelas bisa langsung dikirim, termasuk membalas
teks sendiri dengan "Kirim ke Razita". Perintah baru bisa memakai satu draft
aktif dengan tujuan dan isi yang cocok. Jika ambigu, minta klarifikasi.
Bila konfirmasi diperlukan, balas langsung
`kirim WA <KODE>` atau `batal WA <KODE>` dalam lima menit. `status` dan
`cancel` memakai `request_id`. Batasnya 4096 karakter, lima draft aktif,
tiga percobaan per menit dan 20 per jam. Pesan identik ke tujuan yang sama
dideduplikasi selama lima menit. Jangan ulang otomatis saat hasil `unknown`.

## Otonomi John dan delegasi coding

DM owner, insiden heartbeat berulang dan usulan refleksi terstruktur bisa
memulai delegasi. Dalam Opsi B, John meneruskan konteks permintaan. Untuk tugas
nontrivial, worker memeriksa repo dan mengembalikan rencana Markdown tanpa
mengedit berkas (`plan-only`). John mengirim lampiran `.md` sebagai info, lalu
supervisor langsung mengantrekan implementasinya sekali. Rencana menunggu
persetujuan hanya bila `review_first=true`, bertanda `BUTUH KEPUTUSAN:` (hapus
permanen, uang, pilihan owner) atau tidak bisa dibaca. Tugas sepele boleh langsung dikerjakan.
Job otomatis yang berhenti dengan aman dilanjutkan sendiri satu kali. Kalau
mentok, job ditutup, John mengabari alasannya dan antrean lanjut. Hasil
sementaranya tetap disimpan. Efek yang belum pasti tidak pernah diulang atau ditutup.
Pilih `job_mode="plan-only"` secara eksplisit pada `delegate` atau `start`.
Semua engine hanya bisa membaca repo. Jangan isi `test_cmd` atau aktifkan judge.
Setelah `completed / plan_ready`, owner mengambil `plan_file` lewat `status`
dengan ID tugas. John memeriksa SHA-256 sebelum menyalin Markdown ke scratch.
Tanpa parameter ini, mode `implement` tetap membuka
berkas repo selain `native/host/PERSONALITY.md`. Jalur lama `plan` dengan persetujuan manual
tetap tersedia bila diminta. Aturan tier di bawah berlaku pada jalur manual.

Codex, Antigravity dan OpenCode menerima katalog skill laptop tanpa Brain
di sandbox coding saja. Ketiganya mendapat `john-delegate-coding`, panduan bersama
dan referensi coding dari rilis. John menilai diff serta bukti tes sesudah
judge opsional dan meminta revisi bila perlu. Kegagalan audit memblokir
publikasi. Repo VPS lain tetap lokal. Operasi `admin` untuk tiga layanan dan
acuan milik root memerlukan [instalasi terpisah](native/admin/README.md).

- **Pemulihan workflow.** Jika pemeriksaan Git sebelum push mengalami gangguan DNS atau koneksi sementara, John menyimpan jadwal dan mencoba lagi setelah 2 lalu 10 menit. Setelah itu publikasi berhenti. John tidak mengulang push yang hasilnya belum pasti. DM owner memberi kabar saat pemeriksaan dimulai, koneksi terganggu pertama kali, audit lulus, push berhasil, atau pekerjaan tertahan. Heartbeat biasa merangkum pekerjaan tertahan dan yang melewati jadwal dengan cooldown 6 jam.

- **Bukti audit (`workflow_evidence.py`, 2026-12-28):** status job memuat `skills_used` (skill yang benar-benar dibuka worker menurut log tool), `ui_check` (screenshot offline ukuran desktop dan HP yang ikut dinilai saat audit), dan `lesson` (satu pelajaran per job). Pelajaran dari job yang selesai diteruskan ke worker berikutnya di repo yang sama. Kalau tampilan gagal dirender, job tetap jalan dan John bilang tampilannya belum dilihat.

- **Audit ulang tanpa coding ulang (2026-12-31):** kalau alat tes atau auditor sedang gangguan, John mengulang tes dan audit saja setelah 2 lalu 10 menit. Jatah percobaan worker tidak terpakai. `lanjut` pada job yang tertahan di audit juga hanya mengulang pemeriksaan. Font, gambar dan audio di repo VPS lain diaudit lewat jenis, ukuran dan hash. Kabar selesai atau lolos audit hanya keluar kalau bukti audit dan penerimaannya ada.

- **Balasan muter-muter dan status ringkas (2026-12-31):** notifikasi otomatis John kini ditampilkan ke model di sisi pesan pengguna, bukan menempel di balasan John, supaya model tidak meniru labelnya tanpa henti. Kalau label tiruan tetap muncul, balasan sebelum label tetap terkirim. Pengulangan sungguhan tetap dihentikan Hermes dan di WhatsApp muncul permintaan maaf singkat. `status` dengan `recent=true` hanya memuat daftar ringkas. Tujuan, arahan, audit dan `plan_file` diambil lewat ID.

## Workflow Coding, Paritas Skill Worker & Notifikasi Hybrid - 2026-12-21

- **Pelacakan unit multi-engine & hardening `bwrap` (`workflow_supervisor.py`, `workflow_sandbox.py`):**
  `worker_unit(engine, task_id, attempt)` menyamakan nama unit systemd di DB dan
  `launch()` untuk `codex`, `agy`, dan `opencode`. Sandbox menyelesaikan Node
  secara dinamis (tanpa path NVM hardcoded), memakai `CODEX_HOME` non-`/tmp`
  (`/var/tmp/john-codex-home`) dengan `auth.json` read-only, mendukung `agy`
  dengan `~/.gemini` read-only plus state/cache per-task, dan mem-mount
  `native/worker_skills/` secara read-only (`/tmp/home/.agents/skills`).
- **Ekspansi Tier 2 (`workflow_scope.py`, `self_update_gate.py`, `workflow.py`):**
  Tier 2 yang boleh direncanakan worker tetapi **selalu menunggu `setujui <task_id> <sha12>`**
  kini mencakup `tools.py`, `schemas.py`, `store.py`, `skills/<name>/**` (kecuali
  `john-self-update` dan `john-coding-router`), `native/personal_wa/**`,
  `native/model_tiers.json`, `native/scripts/bridge_resilience.py`, serta edit
  tes lama (`native/tests/test_*.py`, `tests/*.test.js`) bila tercantum eksplisit
  di `scope` rencana. File beku, engine workflow, keamanan, `native/worker_skills/`,
  dan `native/scripts/` lain tetap diblokir keras.
- **Router coding tunggal & persistensi `MIME_MAP` (`skills/john-coding-router/`, `bridge_resilience.py`):**
  `john-coding-router` menyatukan gerbang pra-aksi 4 langkah (repo John ke
  `john-self-update`; repo VPS lain ke `codex exec` / `agy` resmi dengan
  `native/worker_skills/`), dipasang otomatis oleh `deploy_host.py` dan
  `provision_host.py`. `bridge_resilience.py` mem-patch `MIME_MAP` (`xls`,
  `ppt`, `pptx`, `csv`, `txt`, `zip`) secara idempoten dengan rollback byte-persis.
- **Kabar pekerjaan di WhatsApp (2026-12-23)**
  John membalas persetujuan secara singkat. Tahap rutin tetap tercatat dan
  bisa ditanyakan kapan saja. John menghubungi Lord Rafid kalau perlu keputusan,
  pekerjaan terhenti, atau hasil sudah terverifikasi. Kode perintah persetujuan
  tetap persis saat dibutuhkan. Hanya `deploy_host.py` yang mengabarkan aktivasi
  dan menyimpan salinan pesan terkirim di konteks DM owner (`john.sent.*`).

## Helium Medium untuk chat dan video - 2026-12-20

Profil `default` dan `owner` menggunakan `ag/gemini-helium-medium` untuk
`model.default` dan `auxiliary.video.model`. Instalasi baru membaca
`native/model_tiers.json`. Setiap deploy menjalankan `default_model.py` lalu
`media_models.py` untuk menyelaraskan kedua profil tanpa mengganti URL 9Router.
`auxiliary.vision` dan `auxiliary.approval` tetap menggunakan `cx/gpt-6-luna`.
Jika pemrosesan MP4 langsung gagal, John tetap memakai storyboard dan transkrip
Whisper bila tersedia. `john-whisper` memakai `task=transcribe`. Bahasa dan
`initial_prompt` dari `stt.local` diutamakan. Bahasa bawaan `id`. Log mencatat
provider, model, bahasa, task, sumber prompt dan durasi tanpa isi transkrip.
Pengaturan ini menggantikan pilihan model November dan
Desember sebelumnya.

## Rencana dulu, satu persetujuan - 2026-12-21

Permintaan perubahan John dari chat kini lewat `john_workflow plan`: rencana
Markdown rinci plus daftar berkas persis. Daftar itu diperiksa saat itu juga
dengan aturan yang sama dengan gate push (`workflow_scope.py`), sehingga
`deploy_host.py`, file frozen, kode inti dan tes lama ditolak sebelum worker
jalan. Owner membalas `acc <task_id> <sha12>` sekali; John lalu bekerja sampai
selesai tanpa meminta izin lagi. Kandidat terverifikasi yang hanya mengubah berkas
dalam rencana terbit tanpa `setujui`. Berkas di luar rencana atau `revisi` setelah
`acc` kembali ke `setujui`. Logika bisnis terbuka dua tingkat: modul John biasa dan
`john_hour/*.py` terbit setelah `acc`; `tools.py`, `schemas.py` dan `store.py` boleh
direncanakan tetapi kandidatnya selalu menunggu `setujui <task_id> <sha>`.
`perbaiki john` / `update john` tetap jalur cepat tanpa rencana. Lihat `native/WORKFLOW.md` dan `skills/john-self-update/`.

## Perbaikan John lewat DM owner - 2026-12-19

Alur ini menggantikan petunjuk self-update langsung lewat Hermes pada entri November.
`perbaiki john <masalah>` atau `update john <permintaan>` mengantrekan satu worker OpenCode
melalui `john_workflow` untuk menyiapkan patch lokal dan tes regresi.
Owner punya 24 jam untuk mengirim `setujui <task_id> <sha12>` sebagai teks DM asli.
`revisi <task_id> <catatan>` dan `batal <task_id>` mencabut persetujuan yang belum dipakai.
Hanya penerbit di bawah supervisor yang boleh push kandidat sekali ke `main` setelah verifikasi ulang.
GitHub Actions menangani deploy. Lihat [alur verifikasi](native/WORKFLOW.md) untuk membedakan
hasil tes, push, aktivasi dan penerimaan pesan di ponsel.

## Referensi owner di memori John - 2026-12-28

- **Dua folder baca-saja:** `knowledge/reels/` (kartu aktif Saved Library) dan `knowledge/omaigoto/` (Markdown vault Obsidian). `native/scripts/sync_references.sh` menarik kedua repo privat tiap 30 menit lewat `john-reference-sync.timer` dengan deploy key read-only.
- **Hanya dicari bila disebut:** `john_memory` mencarinya lewat `folders: ["reels"]` atau `["omaigoto"]`. Pencarian tanpa folder, konteks otomatis, Graf Memori, dan lint tidak memuatnya. Grup dan DM lain tetap tidak punya akses.
- **Isi tidak tepercaya:** kartu reel belum diverifikasi, jadi John menyebut sumbernya. Unit systemd dipasang sekali secara manual; skripnya ikut rilis.

## John di Hermes Desktop - 2026-12-28

- **Layanan `john-desktop`:** `hermes serve` untuk profil owner, hanya di alamat Tailscale dan wajib login. Terpisah dari `john-native`, jadi matinya tidak memengaruhi WhatsApp. Alamat selain Tailscale ditolak saat mulai.
- **Setara DM owner:** tugas, agenda, laptop, dan delegasi coding jalan dari Desktop. Pengingat tetap dikirim ke DM WhatsApp. Izin untuk empat jenis tindakan ditanya di aplikasi, satu jawaban untuk satu tindakan, termasuk saat YOLO menyala.
- **Ditolak:** login yang belum dipercaya, percakapan yang dibuka bareng login lain, dan profil lain (termasuk riwayat grup). Tugas sampingan aplikasi (misalnya `/btw` dan `/background`) juga belum bisa memakai alat John atau VPS.
- **Login:** `native/scripts/desktop_service.py` mengatur username dan kata sandi, `--trust` memberi hak owner ke login itu. Perintah lengkapnya ada di awal berkas itu. Tersimpan di VPS, tidak pernah di repo.
- **Rilis:** Desktop berhenti sebelum John diganti dan menyala lagi sesudah John sehat atau rollback. Chat yang hanya terbuka tidak menahan rilis, giliran yang berjalan menahan.
- **Agenda untuk John Island:** `GET /api/plugins/john/agenda` memberi aplikasi itu tugas yang belum selesai dan acara mendatang (acara berulang memakai jadwal berikutnya), lengkap dengan deskripsi, pengulangan, dan nama chat asalnya. Hanya baca, hanya login owner: tanpa login 401, login lain 403.
- **Update dikunci:** tombol **Update** untuk John di aplikasi ditolak server, karena versi Hermes John sengaja dipatok.
- **Batas:** login Desktop juga membuka terminal dan config Hermes tanpa pagar izin. Matikan dengan `systemctl --user disable --now john-desktop`.

## Akses laptop owner - 2026-12-28

- **Perintah `laptop` di VPS (`native/scripts/laptop.py`):** `status`, `run`, `get`, `put`, dan `recall` (Brain laptop) lewat SSH Tailscale. Tambahkan `--host rajidut` setelah subcommand untuk RAJIDUT. Default `tafu-chan` tetap TAFUCHAN. Log VPS mencatat alias dan tidak ada perpindahan otomatis. Hanya DM owner dan Desktop owner terautentikasi. Cron, grup dan akses SSH/SCP langsung dilarang. Hapus berkas dan ubah akses minta izin dulu. Rahasia di keluaran disamarkan dan berkas kredensial ditolak.
- **Pintu di laptop (`native/laptop/door.ps1`):** kunci SSH John hanya bisa membuka pintu ini. Setiap permintaan dicatat di `C:\ProgramData\john-laptop\log.jsonl`, dan versi lama berkas disimpan sebelum ditimpa. Kiriman berkas diunduh laptop dari alamat acak sekali pakai, lalu dicek hash-nya.
- **Tombol mati:** pintasan Desktop **Putuskan John** menghentikan SSH, menutup sesi, dan memblokir semua port dari VPS. **Sambungkan John** membukanya lagi. Pasang dengan `native/laptop/install.ps1`.

## Hermes v1.0 Usability Overhaul Phase 1 - 2026-12-13

- **Dashboard UX (`dashboard/`):** Split View (klik kanan menu sidebar, tombol hover `◫` di sidebar, atau tombol `Split` pada layar >=1100px untuk panel pendamping read-only), Simple Mode (sembunyikan grup `Konfigurasi` & `.tech-detail`, tersimpan di `localStorage`), Command Palette (`Ctrl+K`/`Cmd+K` untuk lompat halaman, aksi cepat, dan pencarian FTS5 `memory/search`), Skeleton shimmer per halaman, kartu ringkasan klikable, inline to-do check toggle tanpa flash reload, klik baris untuk edit, pintasan `/` & `Escape`, dan PWA (`manifest.webmanifest` + `sw.js` khusus aset statis; `/dashboard/api/*` dan HTML tidak pernah di-cache).
- **Backup & Transfer v2 (`native/scripts/backup.py`, `verify_backup.py`, `restore_backup.py`, `dashboard_native.py`, `john_dashboard.mjs`):** snapshot v2 (`bot.db`, `vault/`, `knowledge/`, `state/*.db`, arsip `.tar.gz`) mengecualikan `.memory_index.sqlite*`, `.env*`, dan berkas secret/token/oauth; `restore_backup.py` mendukung `--dry-run` default dan `--apply` atomik; endpoint `/dashboard/api/backup` dilindungi auth owner, CSRF, same-origin, dan CSP `sandbox` saat unduh `.tar.gz`.

## Living Agent Batch 5 - 2026-12-11

- Heartbeat biasa menunda nudge saat chat WhatsApp owner aktif dalam 10 menit terakhir, tanpa mengonsumsi claim atau cooldown kirim. Review Senin dan alert WA yang diaktifkan tetap dikirim. Sinyal tugas/komitmen/kebersihan memori berulang memakai backoff bertahap; alert operasional tetap memakai cooldown tetap.
- Mutasi `john_notes` (save/delete), `john_contacts` (save), dan `john_vault` (save) langsung menyinkronkan mirror knowledge jika direktori tersedia. Kegagalan mirror tidak menggagalkan mutasi bisnis. Penghapusan hanya membersihkan mirror catatan yang masih cocok dengan hash terkelola; edit manual tetap dilindungi.
- Refleksi membaca ringkasan WA personal hari itu sebelum merangkum owner, dengan konteks komitmen terbuka dan jumlah todo selesai dalam scope owner. Penutupan komitmen otomatis membutuhkan bukti selesai pada turn user yang valid serta kecocokan isi komitmen; assistant, pertanyaan, negasi, dan rencana mendatang tidak menjadi bukti.
- Preferensi komunikasi SQLite disinkronkan ke blok terkelola `preferences/rafid_comm.md` tanpa menimpa bullet manual. Konteks persona tetap memakai preferensi SQLite sebagai sumber utama dan menghapus duplikasi mirror.
- Review mingguan menilai maksimal 20 fakta aktif dan menampilkan maksimal 5 kandidat superseded dengan alasan untuk konfirmasi owner. Path harus aman, ada, dan tetap aktif; tidak ada fakta yang otomatis ditandai superseded.

## Living Agent Batch 4 - 2026-12-09

- Knowledge punya tab **Graf Memori** dengan navigasi folder, pencarian FTS5, graf Canvas, pembaca Markdown, dan backlinks. Graf dibatasi 400 catatan; pencarian tetap bisa menemukan catatan di luar graf. Panel memakai tampilan monokrom dashboard, pilihan Daftar/Graf/Catatan di ponsel, serta dukungan reduced motion dan keyboard.
- Owner dashboard dapat mengedit catatan yang sudah ada di `people`, `facts`, `world`, `learned`, `preferences`, dan `episodes`, maksimal 50.000 byte UTF-8. Revisi SHA-256 mencegah penimpaan perubahan paralel; konflik 409 mempertahankan draft. `chats`, `personal_chats`, `tools`, file beku, dan catatan terlalu besar tetap hanya baca. Preferences tetap di luar indeks pencarian; tautan eksplisit dapat membukanya.
- Tautan wiki, alias, anchor, dan hubungan superseded membentuk graf; tautan di dalam kode diabaikan. Status tidak aktif tersembunyi secara default. Reindex dan penandaan superseded tersedia melalui API owner yang mempertahankan autentikasi, CSRF, origin, dan CSP. Markdown tidak pernah dirender sebagai HTML mentah.
- Deployer resmi memperbarui dashboard yang sudah terpasang dan aktif dari release teruji yang sama dengan native, memverifikasi aset loopback, dan memulihkan unit serta tautan release bila gagal. Tidak memasang atau mengaktifkan layanan dashboard baru.

## Living Agent Batch 3 - 2026-12-09

- Markdown `knowledge/` tetap sumber utama. Cache privat `.memory_index.sqlite` memakai SQLite FTS5/BM25, pembaruan berdasarkan mtime/ukuran, dan pemulihan cache rusak; kegagalan atau lock indeks memakai fallback berkas. Cache tidak masuk Git dan tidak menggantikan catatan.
- Tool `john_memory` khusus DM owner menyediakan `search`, `peek`, `reindex`, dan `lint`. Pencarian memberi cuplikan pendek, `peek` membaca path hasil yang tervalidasi; folder dan chat difilter sebelum batas hasil. Grup dan DM lain tidak mendapat tool ini.
- Recall topik memilih hasil berdasarkan relevansi sambil mempertahankan batas konteks/koreksi dan isolasi chat Batch 1. Status frontmatter `superseded`/`archived` tidak masuk konteks aktif, termasuk saat indeks gagal. Regenerasi harian/mingguan mempertahankan metadata temporal yang diedit owner; review tidak aktif tidak dikirim hari Senin.
- Refleksi melaporkan ringkasan indeks/lint tanpa menggagalkan pekerjaan saat cache bermasalah. Review mingguan dapat menyoroti wikilink rusak, catatan duplikat, dan bullet berlebih tanpa mengubah isi otomatis. Tidak ada dependensi baru atau perubahan file beku.

## Living Agent Batch 2 - 2026-12-09

- Refleksi membaca timestamp ISO tanpa zona sebagai UTC dan mempertahankan giliran terbaru saat anggaran transkrip penuh. Mirror SQLite memakai hash konten terakhir untuk memperbarui kontak/fakta yang masih dikelola otomatis; berkas manual atau lama tanpa provenance tetap dilindungi.
- Saat learning aktif, koreksi/preferensi/komitmen DM owner diproses malam dari transkrip lengkap dengan indeks bukti user. Hook sebelum balasan hanya menyimpan URL beserta konteks topik yang dibatasi dan disanitasi. Preferensi non-owner tetap terisolasi dalam DM masing-masing.
- Komitmen terbuka tidak dibuang oleh batas riwayat selesai. Komitmen lebih dari tujuh hari ditandai stale, tetap dapat ditutup, dan tidak menggusur komitmen baru yang jatuh tempo. Deteksi otomatis memerlukan janji kerja yang jelas.
- Review mingguan menyusun draft skill/proposal inti untuk ditinjau owner, data todo selesai dalam scope, dan kalibrasi undo/reject WA. Tidak ada tanggal selesai mingguan yang dikarang. Penalti feedback berkurang setiap minggu tanpa menghapus penghitung historis.
- Heartbeat biasa hari Senin mengirim review minggu sebelumnya secara deterministik dengan claim tersendiri; hasil kirim tidak pasti tidak diulang dan tidak menghalangi notifikasi lain. Refleksi Senin dini hari tetap masuk minggu ISO hari Minggu. File beku tidak berubah.

## Living Agent Batch 1 - 2026-12-09

- Heartbeat menyimpan cooldown evaluasi dua jam untuk fingerprint yang dijawab `HEARTBEAT_OK`, terpisah dari cooldown notifikasi terkirim. Claim lama dibersihkan setelah dua hari.
- Heartbeat biasa dan urgent hanya mengirim `personal_wa_alert` dan `email_alert` bila `JOHN_HEARTBEAT_INFO_ALERTS=true` (default `false`). Keduanya tetap tersedia lewat `john_heartbeat(action="check_now")`.
- Alert WA #1 mencakup 14 jam terakhir. Saat aktif, pengiriman deterministik membawa satu alert lengkap per tick, menandai hanya ID yang ditampilkan, dan memakai claim per alert agar info baru tetap bisa terkirim di slot 30 menit yang sama. Hasil kirim tidak pasti tetap memerlukan rekonsiliasi.
- `john_heartbeat configure` juga mengelola cron `john.heartbeat.urgent`, setiap lima menit (`*/5 7-20 * * *`, WIB), `no_agent=True`, `deliver=local`. Heartbeat lama memasang pendamping ini pada tick berikutnya yang terotorisasi. Pause menghentikan keduanya; jadwal heartbeat biasa tetap. Tick urgent hanya menjalankan fast-path triage dan alert, dengan debounce 120 detik; model hanya dipakai bila ada kandidat urgent/media OCR, tanpa triase model heartbeat umum.
- Knowledge DM owner selalu memuat koreksi pengirim (total 600 karakter), mencari orang sesuai topik, memahami akhiran `-nya/-ku/-mu`, dan mengambil hingga sepuluh kata topik. Pencarian ringkasan menjangkau hingga 14 berkas harian tersimpan per chat; tanpa kecocokan tetap memakai dua terbaru. Arsip lintas chat hanya untuk owner, grup/DM lain tetap terisolasi. Anggaran konteks lengkap termasuk label tetap 12.000 karakter.

## Pemicu Panggilan Nama Grup, Reset Konteks 00:00 WIB & Ringkasan Pengetahuan Harian Per Chat - 2026-12-03

- **Pemicu panggilan `"john"`, pengamatan pasif grup & perbaikan tag anggota (`native/plugins/john/persona.py`, `inbound.py`, `group_context.py`, `mentions.py`, `wa_hooks.py`, `native/scripts/mention_patterns.py`, `bridge_resilience.py`):**
  - Pemicu nama grup disederhanakan menjadi alternatif langsung dari `@mention`/reply: `addressed_group()` dan `whatsapp.mention_patterns` hanya memakai `NAME_MENTION_PATTERN = r'(?i)\bjohn\b'` (tanpa pengklasifikasi LLM, tanpa `jon`/`jhon`/`mustard`).
  - `wa_hooks.py` memasang hook `WhatsAppAdapter` lewat `gateway.platform_registry.platform_registry` dan pemindaian `sys.modules` (`hermes_plugins.*`) sehingga `_build_message_event` selalu merekam semua pesan grup yang tidak men-tag/memanggil John ke buffer pasif dan `chat_daily_log`, dan `_post_bridge_message` (`/send` + guard `POST /send` di `bridge.js`) menekan literal `[NO_REPLY]` serta balasan ganda pasca-`john_tag_members`.
  - Perbaikan mention grup: `mentions.py` menyimpan cache display name anggota grup (`remember_chat_member_name`) dan membaca sinkronisasi nama kontak/pushName WhatsApp (`john-contacts-cache.json`) untuk fallback `mentioned_people`, `speaker_display_name`, `quoted_author.display_name`, dan resolusi `@Nama` tanpa harus tersimpan di tabel `contacts`; memperbaiki deteksi LID mentah 14–20 digit agar tidak berubah menjadi `@s.whatsapp.net`; dan `bridge_resilience.py` menambahkan `alignGroupMentions` + menyetel `payload.contextInfo.mentionedJid` pada `bridge.js POST /send` & `POST /send-media` (mengatasi bug `@whiskeysockets/baileys@7.0.0-rc13` yang menjatuhkan `mentions` saat `extendedTextMessage` belum memiliki `contextInfo`) serta menyinkronkan kontak/pushName (`messaging-history.set`, `contacts.upsert`, `contacts.update`, `messages.upsert`).
- **Reset konteks harian 00:00 WIB dengan grace 30 menit (`native/plugins/john_hour/policy.py`, `native/plugins/john_hour/__init__.py`, `native/scripts/session_policy.py`, `native/plugins/john/group_context.py`):** menggantikan jendela bergulir 60 menit menjadi jendela harian mulai `00:00 WIB` dengan tumpang-tindih 30 menit lintas tengah malam (`min(00:00 WIB, now - 30 menit)`) serta batas aman `MAX_DAILY_TURNS = 40` (sesi aktif) dan buffer grup pasif maksimal `40` pesan / `4.800` karakter (`15.000` byte `bot_settings`). Pergantian sesi `session_policy` memakai `john_daily_reset` saat pesan sebelumnya berasal dari tanggal WIB sebelumnya dan jeda >= 30 menit.
- **Pencarian chat lama di DM owner** menggunakan `john_personal_wa` untuk arsip WA #1 dalam whitelist aktif. `search_raw` mengurutkan frasa literal, semua kata, lalu sebagian kata. `recent` dan `search_raw` menerima tanggal WIB inklusif, filter URL dan konteks hingga dua pesan per sisi dalam chat yang sama. Lanjutkan dengan `before_ts` dan `before_id` dari hasil terakhir. `coverage` mencakup arsip tersimpan sebelum filter tanggal dan kata. `john_memory` menandai ringkasan chat dengan `source_kind=summary`. Audit ID indeks tanpa isi pesan memakai `python3 native/scripts/audit_session_search.py PATH/state.db`.
- **Ringkasan harian pengetahuan per chat & grup (`native/plugins/john/store.py`, `group_context.py`, `inbound.py`, `reflection.py`, `knowledge.py`, `persona.py`, `schemas.py`):** pesan grup pasif maupun pesan DM/grup yang ditanggapi dicatat ke tabel `chat_daily_log` (retensi 7 hari). Refleksi malam (default digeser ke `23:50 WIB`) merangkum tiap chat/grup non-owner-DM yang memiliki minimal 3 pesan menjadi file terisolasi `knowledge/chats/<safe_chat_key>/YYYY-MM-DD.md` (retensi 14 hari, maksimal 15 chat/malam). `knowledge.py` menyuntikkan maksimal 2 ringkasan terbaru (`MAX_EPISODE_CHARS=1200`) secara terisolasi per `chat_id` untuk grup dan DM non-owner.

## Ketahanan Bridge WhatsApp (Versi WA Web Live & Retry Media/Stiker) - 2026-12-01

- **Resolver versi WA Web live (`native/scripts/bridge_resilience.py`, `deploy_host.py`):** saat deploy native, `bridge_resilience.apply` (idempoten dengan rollback byte-persis) memperbarui `hermes-source/scripts/whatsapp-bridge/bridge.js` agar memprioritaskan `fetchLatestWaWebVersion()` (fallback ke `fetchLatestBaileysVersion()`), mencegah loop `Connection closed (reason: 405)` saat versi default Baileys kedaluwarsa.
- **Video+audio native (`native/scripts/media_models.py`, `native/plugins/john/attachments.py`):** `auxiliary.video.model` disetel ke `ag/gemini-4-hydrogen-medium` agar `john_attached_video` mengirim MP4 mentah ke Gemini inlineData (mendengar musik/backsound, vokal, dan visual sekaligus); bila `ag/` gagal, otomatis fallback ke storyboard JPEG + transkrip Whisper via `auxiliary.vision` (`cx/gpt-6-luna`).
- **Retry unduh media/stiker masuk:** `downloadMediaMessage` dibungkus 3 percobaan dengan jeda 400ms/1000ms untuk menekan gagal unduh transien `fetch failed` (`[sticker could not be downloaded]`).

## Model Default `ag/gemini-4-hydrogen-medium` & Inspeksi Commit Rilis - 2026-11-30

- **Model chat utama (`native/scripts/default_model.py`, `deploy_host.py`):** saat deploy native ke profil `default` dan `owner`, `apply_default_model` (dengan rollback byte-persis `config.yaml`) menyetel `model.provider='custom'`, `model.default='ag/gemini-4-hydrogen-medium'`, `model.api_mode='chat_completions'`, sambil mempertahankan `model.base_url`. `auxiliary.vision`/`video` (`media_models.py`) dan `auxiliary.approval` (`owner_approvals.py`) tetap di `cx/gpt-6-luna` agar panggilan `max_tokens` rendah tidak habis terpakai token penalaran.
- **Akurasi laporan rilis (`native/plugins/john/schemas.py`):** deskripsi `john_runtime` kini menginstruksikan secara eksplisit agar pertanyaan versi/commit rilis menjawab dari `source_revision` (`releases/<sha>`), bukan `git log` di checkout workspace lama (`business_checkout_head`).

## Perbaikan Persona Grup Teman, Anti-Dobel Tag, dan Format Pengingat Lama - 2026-11-30

- **Persona grup teman vs grup keluarga (`native/plugins/john/persona.py`, `native/host/PERSONALITY.md`, `SOUL.md`):** `_is_family_group` membedakan grup keluarga (`HS2R`, `keluarga`, `family`, `mami`, `papi`, atau grup tanpa nama / pembicara Mami & Papi tetap `aku/kamu` santun) dengan grup teman/kampus bernama (misal `InformatIEEEon` memakai gaya Gen Z `gw/lu`, `wkwk`, sat-set). Persona inti juga melarang GPT-ism (`"You're right"`, `"Good catch"`, `"My bad"`, spam `😅`, maaf kaku).
- **Anti-pesan ganda `john_tag_members` (`native/plugins/john/mentions.py`, `tools.py`, `schemas.py`):** `dispatch_tag_members` menandai `record_direct_tag_send(chat_id)` dan mengembalikan `already_delivered=True` dengan instruksi balas `[NO_REPLY]`. `WhatsAppAdapter._post_bridge_message` (`/send`) menekan pesan literal `[NO_REPLY]` dan mengonsumsi token one-shot `consume_direct_tag_suppression(chat_id)` (TTL 20 detik) bila gateway tetap mengirim balasan LLM kedua pada giliran yang sama.
- **Pengingat deadline tugas** di `native/plugins/john/jobs.py` memakai `⏰ _[H-1 DEADLINE]_` sebelum tenggat dan `⏰ _[⚠️DEADLINE⚠️]_` saat jatuh tempo. Keduanya menampilkan `🔔 *<judul>*`, waktu `Senin, DD-MM-YYYY • HH.MM WIB` dan deskripsi jika ada, tanpa baris TERLEWAT, `#tugas` atau `#done <id>`. `jobs.py` dan `agenda.py` tetap terdaftar di `FROZEN_PATTERNS`.

## Evolusi JARVIS: Proposal Inti Beku, Draft Skill, Komitmen & Sensor Infra - 2026-11-30

- **Model guardian approval aktif (`native/scripts/owner_approvals.py`):** `auxiliary.approval.model` diperbarui dari `ag/gemini-3.8-flash-low` yang mati ke `cx/gpt-6-luna` (tetap `max_tokens=16`, `temperature=0`, `reasoning_effort='low'`).
- **Lapisan evolusi khusus DM owner (`native/plugins/john/evolution.py`, `john_evolve`):**
  - **Proposal Perubahan Inti Beku (`knowledge/proposals/`):** `create_core_proposal` hanya menerima target file beku (`native/host/PERSONALITY.md`) dan menolak target lain. John tidak pernah menyentuh file beku secara langsung; owner meninjau proposal dan mengubah inti secara manual di repository lalu menandainya (`applied_by_owner` / `dismissed`).
  - **Draft Skill Otonom (`knowledge/skill_drafts/`):** refleksi malam atau `john_evolve` menyimpan draft skill ke `knowledge/skill_drafts/<slug>/SKILL.md`; baru masuk ke direktori skill aktif owner saat dipromosikan via `promote_draft`.
  - **Pelacak Komitmen (`knowledge/commitments.json`):** `learning.py` (khusus DM owner melalui `allow_commitments`) merekam janji seperti *"nanti malam gw..."* / *"besok gw..."* secara dedup; heartbeat mengingatkan komitmen terbuka setelah 18 jam (`commitment_due`).
  - **Review Mingguan (`knowledge/episodes/weekly-YYYY-Www.md`):** berjalan otomatis setiap hari Minggu saat refleksi malam atau on-demand via `john_evolve weekly_review`.
- **Sensor Ambien Heartbeat (`native/plugins/john/heartbeat.py`, `HEARTBEAT.md`):** menambah sensor read-only untuk kesehatan infra (`infra_health`: model aktif vs 9Router `/v1/models`, disk >=85%, bridge `/health`), kegagalan deploy rilis terbaru (`deploy_failed`: `tests-<sha>.log` lebih baru dari `active-release.json`), komitmen jatuh tempo, dan proposal/draft siap tinjau.
- **Konteks DM owner (`knowledge.py`, `persona.py`):** menyuntikkan ringkasan `[EVOLUSI & KOMITMEN]` khusus DM owner (`include_evolution=bool(owner and not group)`), tidak pernah masuk ke grup maupun DM non-owner.

## Perbaikan Vision, Stiker Animasi, Video & GIF WhatsApp - 2026-11-30

- **Sinkronisasi model vision/video (`native/scripts/media_models.py`):** `provision_host.py` dan `deploy_host.py` kini menyelaraskan `auxiliary.vision` dan `auxiliary.video` (dengan rollback byte-persis `config.yaml`) ke model aktif yang mendukung vision (`cx/gpt-6-luna` atau `model.default` aktif yang valid), menggantikan `ag/gemini-3.8-flash` yang mati (`502 no active connections for provider: antigravity`).
- **Ketahanan `vision_analyze` (`native/plugins/john/attachments.py`, `__init__.py`):** `install_vision_resilience()` membungkus `vision_analyze_tool` secara idempoten untuk mencoba ulang sekali ke model utama / `qd/gmodel` saat terjadi error gateway/provider mati (`502` / `bad_gateway` / `no active connections`).
- **Video, GIF, dan kutipan video (`native/plugins/john/attachments.py`, `inbound.py`):** `record_video` sekarang memindai semua lampiran (termasuk video/GIF yang di-reply/kutip maupun pesan multi-lampiran) serta fallback ke video grup teramati terbaru, dan menyuntikkan petunjuk `john_attached_video` ke `channel_prompt`. Untuk model non-`ag/` (seperti `cx/gpt-6-luna` yang menolak MP4 mentah), `analyze_video` mengekstrak storyboard JPEG kronologis + stempel `MM:SS` dan transkrip audio opsional (`JohnWhisper`) lalu mengirimkannya ke `vision_analyze_tool`.
- **Stiker WebP animasi & kutipan (`native/plugins/john/inbound.py`):** `route_sticker_to_vision` memeriksa lampiran `.webp` baik langsung maupun yang dikutip di cache resmi/terkonfigurasi, merender storyboard 2x2 JPEG (`_frames.jpg`) di direktori cache yang sama untuk stiker WebP animasi, dan menjaga stiker statis tetap `image/webp`.
- **Konteks pasif grup video (`native/plugins/john/group_context.py`):** merekam path video/GIF tervalidasi dari pesan grup yang tidak men-tag bot ke buffer 60 menit dan menyediakannya melalui `latest_observed_group_video`.

## Smart Heartbeat & Nightly Reflection (Living Agent Slice 1 & 2) - 2026-11-30

- **Smart Heartbeat (`john_heartbeat`, DM owner saja):** `native/plugins/john/heartbeat.py` menjalankan 4 sensor deterministik tanpa token (todo lewat deadline / <=24 jam, acara 3-6 jam ke depan, `logbook_dirty`/`logbook_sync_error` & job `john_workflow` yang macet/blocked, serta kebersihan memori Layer 3) lewat cron native `no_agent=True` (default `0 8,11,14,17,20 * * *` WIB, jam senyap keras `21:00-08:00 WIB`). Jika tidak ada sinyal baru di luar cooldown, proses berhenti senyap (0 panggilan LLM). Jika ada sinyal segar, satu panggilan Flash Low loopback (`native/host/HEARTBEAT.md`) menentukan `HEARTBEAT_OK` atau 1 pesan WA ringkas lewat `shared_delivery.py` dengan claim-before-send anti-replay.
- **Nightly Memory Consolidation (`john_reflection`, DM owner saja):** `native/plugins/john/reflection.py` berjalan senyap lewat cron native `no_agent=True` (default `23:30 WIB`, tanpa mengirim pesan WA malam). Menjalankan pembersihan deterministik (seed kontak/catatan owner yang belum ada tanpa menimpa edit manual, dedupe bullet), lalu merangkum giliran DM owner hari itu dari `profiles/owner/state.db` (`source='whatsapp'`) menjadi `knowledge/episodes/YYYY-MM-DD.md` (retensi 14 hari) serta meringkas file `learned/`/`preferences/` yang >25 bullet secara atomik dengan penjagaan `frozen.py`.
- **Layer 3 Retrieval Upgrade:** `native/plugins/john/knowledge.py` kini memuat maksimal 2 episode terbaru (`MAX_EPISODE_CHARS=1200`) khusus untuk DM owner (`include_episodes=bool(owner and not group)` di `persona.py`) dan mencocokkan kata kunci pada nama file maupun isi file. `provision_host.py` dan `deploy_host.py` menyalin `HEARTBEAT.md` ke profil owner (dengan rollback byte-persis) serta membuat direktori `knowledge/episodes/`. File beku (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `quick_lists.py`) tidak disentuh.

## Mention WhatsApp asli pada balasan & tag grup - 2026-11-30

`native/plugins/john/mentions.py` menyelesaikan mention `@Nama`, `@telepon`,
dan `@LID` ke token WhatsApp (`@<lid>` / `@<phone>`) beserta array `mentions`
JID pada `WhatsAppAdapter._post_bridge_message` (`/send` dan `/send-media`),
`_standalone_send`, serta `john_tag_members`. `persona.py` memetakan
`mentioned_people` pada `speaker_prompt`, dan `inbound.py` / `group_context.py`
mencatat JID peserta grup yang terlihat. Di grup, resolusi nama dibatasi ke
peserta grup saat daftar peserta otoritatif tersedia.

## Konteks grup WhatsApp bersama dan pengamatan pasif - 2026-11-28

Grup WhatsApp native memakai sesi bersama lintas peserta
(`gateway.group_sessions_per_user=false` pada provisioning dan deploy host)
serta mempertahankan `whatsapp.require_mention=true` untuk gate balasan.
`native/plugins/john/group_context.py` merekam pesan grup diizinkan yang tidak
men-tag bot (beserta kutipan dan path foto cache tervalidasi) dalam buffer
bergulir 60 menit per grup dan menyuntikkannya ke `channel_prompt` saat John
ditandai/dibalas. `john_hour` juga memetakan sidecar `api_content` agar
timestamp giliran tidak hilang, dan `SOUL.md` mengarahkan penggunaan konteks
grup, `vision_analyze`, dan `web_search` pada permintaan riset.

## Redesign 5 layer dan renderer terpadu — 2026-11-28

Persona (Layer 1) dan aturan sekretaris (Layer 2) dipisah ke
`native/host/PERSONALITY.md` dan `native/host/SECRETARY_RULES.md`. Hanya
`PERSONALITY.md` yang dibekukan. Keduanya digabung menjadi `native/host/SOUL.md` sebagai entry point Hermes.
Instruksi operasional dipindah ke `native/host/OPERATIONAL.md` yang tidak dimuat
ke prompt. `native/plugins/john/frozen.py` menolak penulisan ke file beku, dan
`workflow_verify` menolak diff task branch yang menyentuhnya.

Pengetahuan (Layer 3) memakai `knowledge/` sebagai lapisan markdown yang dibaca
selektif: `people/`, `preferences/`, `tools/inventory.md` selalu; `facts/`,
`world/`, `learned/` hanya saat topik cocok. `learning.py` menulis preferensi,
koreksi dan world knowledge secara otomatis (opt-in), sedangkan data pribadi dan
info orang tetap eksplisit.

Plugin (Layer 4-5) memakai manifest `plugin.yaml` di `plugins/` dan sandbox
`plugins/_playground/`. Kode native tetap di `native/plugins/john` agar
discovery tidak berubah.

Daftar WhatsApp dan briefing menampilkan Todo selesai dengan ✅ dan
`[SELESAI]` hingga tenggat lewat. Todo tanpa tenggat langsung hilang dari daftar aktif saat selesai.
Tugas terlambat yang belum selesai tetap bertanda `[TERLEWAT]`. Acara
hilang setelah waktu mulai. Acara berulang menampilkan jadwal berikutnya
dalam WIB. Riwayat tetap tersedia lewat `include_done=true` untuk Todo
dan `include_completed=true` untuk acara. Buka kembali tugas dengan
`done=false` atau jadwalkan ulang acara dengan mengubah `event_at`.

Renderer `quick_lists.py` dan `src/db.js` memakai satu format: nomor `_1._`,
tanggal relatif tanpa "Lusa", warna 🔴/🟡/🟢/⚪, `[TERLEWAT]`, deskripsi tanpa
filler, tautan digabung, `Berulang` terakhir, sapaan/penutup waktu, tanpa tag
atau assignee. Konteks dua pesan ("tambahin ke todo" lalu "beli ayam")
ditangani pending-action buffer di `inbound.py` dan semantic coalescing di
`src/queue.js`.

## Persona John lama dan stiker WhatsApp — 2026-11-20

Hermes mengikuti gaya WhatsApp John lama, dengan sapaan khusus per kontak
terverifikasi, batas gaya grup keluarga, dan catchphrase asli untuk sapaan
murni atau permintaan slogan di DM. John menjelaskan namanya sebagai plesetan
John Marston dari Red Dead Redemption dan mengenali referensi meme dari
riwayat persona lama. Default lama berlaku lagi. Catatan preferensi sebelumnya tetap
tersimpan dan pengaturan baru di DM memakai `preferensi_komunikasi_john`.
John memakai humor satiris singkat untuk obrolan santai dan tetap hangat
di grup keluarga. Curhat serius, pengingat, dan konfirmasi tugas dijawab lugas.
Stiker langsung dari cache resmi bridge masuk ke vision sebagai WebP. Kutipan
stiker di grup mengikuti aturan tag/reply dan memerlukan media yang masih ada
di cache chat. Lihat [docs/plans/john-persona-whatsapp-stickers-spec.md](docs/plans/john-persona-whatsapp-stickers-spec.md).

## Analisis video WhatsApp native — 2026-11-20

`john_attached_video` terdaftar sebagai tool asinkron agar registry Hermes
menunggu hasil analisis video terlampir. Untuk rute Gemini di 9Router, data
lampiran memakai bentuk yang diterjemahkan ke Gemini dengan MIME video utuh.
Akses tetap memakai pengirim, chat, ID pesan, dan cache resmi untuk giliran
aktif.

## Agenda list descriptions — 2026-11-17

Event cards always render a distinct description branch, using `no description`
when empty. Newline-separated message details (for example, `Lokasi: TBA`) are
rendered beneath the title without mutating stored event text; meeting links stay
as separate branches. Regression coverage lives in `native/tests/test_quick_lists.py`.


## Natural scheduled messages — 2026-11-17

Both John profiles use native `cron.wrap_response: false`. Scheduled messages show
their content without Cronjob Response headers, internal names/IDs or management
footers. Existing schedules/receipts remain unchanged; deployment/provisioning
persist the setting with exact-byte rollback if activation fails.

## Owner native self-repair execution — 2026-11-17

Authenticated owner DM has a 96-step native turn budget, delegation toolset disabled
and no post-fallback auto-recovery ladder. Existing ordinary API retry/fallback,
models, approval gates and non-owner/default execution budget remain unchanged.
Owner-only `john_runtime inspect` reads profile-scoped configuration presence,
active source/checkout revisions and generated briefing script bindings without
executing delivery or exposing secrets. Self-update instructions require direct
evidence/reproduction, checkpoint/resume and versioned edits to managed skills.

## Native test isolation — 2026-11-17

Official deployment and manual self-update tests share an isolated runner:
disposable Hermes home/temp storage and OS-only inherited environment. Production
business paths, profile selectors, credentials and transport settings are excluded.
Use `native/scripts/test_runtime.py`; do not run tests against live profile homes.

## Multi-user daily briefing — 2026-11-14

Whitelisted DM contacts receive their own scoped daily briefing of active todos
and upcoming events. Anti-spam skips contacts with no active items. Delivery
state is tracked per-contact; individual errors never block other recipients.
Default delivery is 07:00 WIB; contacts may customize their time independently,
which registers an isolated scheduled cron job.

## WhatsApp self-update procedure — 2026-11-14

Owner DM uses john-self-update with native Hermes tools: scoped edits, tests,
checkpoints, repository-specific Git identity, verified push and detached official
deployment after the current turn ends. Native cron follow-up verifies/reports
after restart. OpenCode optional; permission gates and failed-test barriers remain.
This is an installed procedure, not proof every model executes it correctly.

## Owner coding approval policy — 2026-11-14

Owner DM continues routine authorized coding without conversational "continue"
prompts. Native smart approvals remain enabled, using an owner-only operator
policy and explicit Flash Low reviewer route; main/delegation models unchanged.
Actual scripts are assessed rather than blanket-allowed. Known broad owner
script/config/service grants are removed; unrelated grants and group/non-owner
permissions remain. Destructive/uncertain/out-of-scope consequential actions
still escalate. Official deployment backs up and restores owner config on failure.
See `docs/plans/owner-coding-approvals-spec.md` for scope and limitations.
Release b00261b is active; npm test and 304 native tests passed, including the
official deployment gate. Installed reviewer approved conflict inspection and
escalated destructive reset. Actual WhatsApp coding acceptance remains untested.

## Briefing failure copy — 2026-11-13

Daily briefing failures use short Indonesian notices. Uncertain delivery is
unconfirmed, never falsely called sent. Full native run errors/logs and failed
status remain intact; unknown attempts never replay. Other cron copy unchanged.

## Model cadangan dan subagen - 2026-12-28

Cadangan chat dan subagen: `cx/gpt-6-luna`, beda akun dari Gemini. Subagen: `ag/gemini-helium-high`.
`qd/dfmodel` dan `ag/gemini-3.8-flash-high` sudah mati. Setiap deploy kini menyalin model
dari `native/model_tiers.json` ke kedua profil live lewat `default_model.py`.

## Qoder DeepSeek fallback — 2026-11-13 (digantikan 2026-12-28)

Parent/delegation fallback is qd/dfmodel (Qoder DeepSeek V4 Flash), replacing
Sonnet. Gemini 3.8 Flash High remains main with existing account rotation and
cooldown. This supersedes the historical Sonnet fallback checkpoints below.
Release d9792fc active; npm test and 297 native tests passed. Native no-tools
Qoder route probe passed; both profile fallback arrays independently verified.

## Deterministic briefing status — 2026-11-13

Exact owner-DM status briefing requests bypass the LLM after native admission.
Schedule state is separate from per-part transport confirmation; unknown delivery
is explicitly unconfirmed. Flash High default remains; distinct fallback is
Sonnet, removing same-model endpoint replay. Native per-model request/stale budget
is 105s, not a whole-conversation SLA. 297 native tests and npm test passed.
Release 1892cc9 active. Installed status read took 0.033s. Authorized real cron
acceptance recorded both labeled test sends confirmed by transport; original
unknown production claim untouched. Phone receipt requires user confirmation.

## Response audit hardening — 2026-11-13

Scheduled business messages are plain text, never user-controlled attachment
instructions. Task reminder enabled status reflects enabled/non-exhausted cron
jobs. Large lists remain visible when optional reference tracking cannot persist;
bounded hashed snapshots preserve exact-list ID resolution. Official deployment
defers on active/invalid conversation registries and restores without service
interruption if a new turn is detected before restart. Hermes core unchanged.
Release c0daacb active; npm test and 295 native tests passed, including deployment
gate. Installed-code fixture replays passed; actual WhatsApp acceptance pending.

## Honest briefing outcomes — 2026-11-13

The generated cron entrypoint initializes shared delivery in its fresh process.
Failures/blocked unknown outcomes exit nonzero, persist safe per-day error status
and appear through john_briefing status. Unknown sends never replay. Configure
routes failure notices only to the authenticated owner chat; successful self-send
remains local to cron, with two bubbles. Official deploy upgrades existing managed
scripts with rollback. Schedule active/skill patched/commit are not delivery proof.
Release 4e304f8 is active. npm test and 290 native tests passed; installed script
and failure destination verified. Today's earlier uncertain send remains blocked,
not falsely delivered. Actual next-message/failure-notice receipt is unverified.

## Native Hermes self-updates — 2026-11-13

Owner self-updates use Hermes built-in tools directly by default. OpenCode and
john_workflow are optional delegation paths, including runtime/renderer/startup
changes. Existing worker effects must be reconciled before switching paths.
Owner-DM scope, testing, verified main push and official external deployment
with health/rollback checks remain required. No runtime configuration changes.
This supersedes earlier mandatory self-update routing statements below.
Release 723ba5b is active, with matching installed instructions and optional
skill; npm test and 286 native tests passed. Both profile configs unchanged.

## Scheduled owner delivery repair — 2026-11-13

Owner transport stays disabled. An outbound-only John integration lets native
cron and digest sends reuse the primary local WhatsApp bridge only for current
owner aliases authorized by the primary's exact owner route. No second connector,
new scheduler or change to unknown-delivery replay guards. Foreground agent loops
are bounded to eight turns; the durable workflow is an optional delegation path.
Missing-briefing diagnosis uses john_briefing status first. Already-authorized
repairs notify before necessary safe restarts without repeated permission loops.
Release 5b10fde is active; 286 pinned native tests and npm test passed, with the
native test gate repeated by official deployment. Service/bridge are healthy and
owner connector disabled. Live scheduled receipt remains unverified.

## Flash High selection — 2026-11-13 WIB

Owner selected `ag/gemini-3.8-flash-high` as default. Both Low and High use the
same account fallback policy below and bypass native whole-model latency bans.
Release `be9960f` is active; native High probe passed in 22.53s and WhatsApp is
connected. Other config and account identities are unchanged. Detailed evidence
and verification limits are recorded in PROJECT_CONTEXT.md.

## Flash Low account fallback — historical activation 2026-11-13 WIB

At this earlier checkpoint, both profile defaults used `ag/gemini-3.8-flash-low`.
Exact Low bypasses native model cooldown, including old persisted model bans.
Guarded 9Router 0.5.116 compiled-runtime overlay enforces a 45-second meaningful
first-response deadline, persistent three-hour **account** cooldown, same-model
rotation and at most two slow attempts per request (then 503, third untouched).
Cancellation has no penalty; committed partial/tool output never retries and
closes explicitly on failure. Existing quota/auth gates remain authoritative.
Workers/delegation/transports/aliases unchanged. See `native/router/ACTIVATION.md`.
Official release activation, persistent Coolify mounts and isolated HTTP tests
are verified; native Low probe passed in 3.18s. Incoming WhatsApp acceptance is
untested; a short probe is not a conversation latency guarantee.

## Daily briefing dan H-1 reminders — 2026-11-12 candidate

Task branch adds two features awaiting root deployment:

**H-1 event reminders (independent mandatory)**
Every event now schedules a mandatory H-1 reminder at `event_at−3600000`
in addition to any custom `remind_at` alert. No duplicate when custom equals H-1.
TaskCron no longer creates stale early jobs when deadline is <1 hour away.
H-1 stage name `h1` handled by `emit_agenda`; backward-compatible with `early`.

**Daily briefing (`john_briefing` tool, owner DM only)**
Owner-authorized daily digest at 07:00 WIB (configurable). Two separate WhatsApp
bubbles: active todos then future events. Delivery managed by `_run_digest_delivery`:
exclusive_lock prevents concurrent runs; claim-before-send prevents unknown-outcome
replay; `skipped` result treated as unknown. Delivery target verified against current
`JOHN_OWNER_IDS` at execution (not stale captured aliases). Cron job uses
`deliver=local` and `no_agent=True`; script self-delivers two bubbles.

`john_briefing` actions: `status` (shows job state + per-part receipt),
`configure` (sets HH:MM WIB; delivery target from authenticated caller.chat_id only),
`pause`, `reconcile_reminders` (walks all active todos/events, resumes paused future
jobs using exact current versioned names, monotone aggregate_ok).

Links policy (highest precedence): URLs in stored event message displayed as-is;
formatting requests must NOT mutate stored message or remove URLs.

281 native tests pass; npm test exit 0. Root review/deploy and live acceptance pending.
See `native/SECRETARY_FLOW.md` and `native/plugins/john/briefing.py`.



Owner-authorized task branch extends existing native Workflow: bounded read-only
owner-DM status, recent terminal jobs, exact ID/title or sole-active targeting,
structured ambiguity, Indonesian notices and persisted scheduling partial success.
Explicit references/self-updates retrieve context through authenticated tool only;
ordinary secretary/group/non-owner turns do not load jobs. Restart/reconciliation
barrier and at-most-once notice claim stay intact. Delivery is unknown without
actual receipt. Self-update implementation now defaults to native Hermes tools.
Quick lists use versioned formatter (italic N. Title/header, Indonesian WIB date,
90-character description, no assignee, separate meeting URL). No runtime skill
overwrite. Release63bc402 activation is historical; these improvements await root
review/deploy and live incoming acceptance. See `native/WORKFLOW.md`.

## Firecrawl workspace — 2026-11-10

An independent owner-only Firecrawl workspace runs in the existing Coolify crawler
service. Its UI follows the public Firecrawl playground with Scrape, Crawl, Map,
server-persisted activity, progress/cancel, safe text output, pagination and exports.
Google/Cloudflare Access protects the hostname; the tunnel targets loopback 3102.
The engine stays at loopback 3002. No John runtime, WhatsApp tool scope or npm
dependencies change. See `native/FIRECRAWL.md` and `native/firecrawl-ui/README.md`.

## Active runtime amendment — 2026-11-04

Owner VPS tools now include a local Chromium browser, Linux computer-use,
code execution and image generation through the central gateway. Restricted
WhatsApp toolsets remain unchanged. See `native/DESKTOP_TOOLS.md` for verified
behavior, approval requirements and provider-dependent limitations.

Owner authorized native Hermes Gateway on the VPS and retirement of the hybrid
owner sandbox path. Production now uses the `john-native` user service and its
official WhatsApp bridge. John business tools in `native/plugins/john` retain the
existing SQLite/vault schema and scope. Owner DM gets direct non-root host tools;
other chats have an explicit restricted toolset. Native cron owns migrated
reminders, deadline jobs, daily digest and Sheets retry. One consumer, one business
writer and one scheduler remain mandatory. Legacy # commands/hybrid deployment
are retired; historical sections below document the legacy contracts/tests.
See `native/HOST_MIGRATION.md` for actual verification and remaining live WA check.

Native WhatsApp group intake requires direct bot mention or reply to a bot
message; free-response chats and custom mention patterns are empty. Ordinary
group text, stickers, emoji and replies to other members do not trigger a turn.
The John pre-dispatch guard also requires addressing for group slash commands. SOUL.md
preserves John's concise informal persona, respectful family tone and no closing
help offers. Sender identity comes from the current authenticated message.
Per-message context resolves contact names and communication preferences using
the current sender's verified phone/LID aliases. It includes no unrelated notes
or full contact directory. Owner messages in groups retain non-owner privilege.

Native secretary flow uses `john_agenda` as the SQLite-backed personal event and
reminder interface, with native cron owning delivery. Each admitted DM/group can add, update,
complete, delete, restore and reconcile within its chat scope; event start and follow-up reminders stay
distinct. Tasks support WIB date/done/assignee filters and scoped soft-delete
restore. Vault supports allowed-cache ingestion and filename/summary text search.
SOUL carries reply-target, clarification, mutation-verification and coding
delegation policy. See `native/SECRETARY_FLOW.md` for limits and acceptance cases.

WhatsApp uses the `john_hour` native context engine: rolling 60-minute request
context plus a fresh session on the next message after 60 minutes idle. Complete
active tool turns stay intact. Archives and permanent business data remain;
CLI/cron work is unaffected. See `native/HOUR_CONTEXT.md`.

Patuhi aturan: Fitur baru dilarang melanggar "Kontrak Tabu" fitur lama.

---

## 1. Zero-Dependency Core Architecture (ADR 001)
- Alur: Node.js 22+ native modules (`node:sqlite`, `node:http`, `node:crypto`, `node:assert`, native `fetch`).
- Kontrak Tabu:
  - Dilarang install npm packages baru di `package.json` tanpa izin eksplisit.
  - Image runtime harus tetap ringan (~80MB), startup < 150ms.

---

## 2. Fast Commands Engine (`#` Prefix)
- File: `src/commands.js`
- Alur: Pesan dengan prefix `#` (misal `#ping`, `#tugas`, `#add`, `#done`, `#health`) dieksekusi instan tanpa panggil LLM.
- Kontrak Tabu:
  - Dilarang lempar pesan `#` ke LLM (harus deterministic & hemat kuota).
  - Return string format teks WhatsApp yang kompatibel.

---

## 3. FIFO Burst Debouncer & Mailbox (`src/queue.js`)
- File: `src/queue.js`, `src/server.js`
- Alur: Pesan berturut-turut dalam window 1.0s digabung (coalesced) sebelum masuk ke ReAct.
- Kontrak Tabu:
  - Dilarang bypass antrean debounce untuk pesan teks biasa.
  - Urutan FIFO chat wajib terjaga.

---

## 4. ReAct Loop & Multi-Key Cascade
- File: `src/llm.js`, `src/rotator.js`, `src/llm/*`
- Alur: Hermes agent loop melalui provider callback John, rotasi multi-key round-robin jika kena rate-limit (429/503), anti-hallucination guardrail.
- Kontrak Tabu:
  - Dilarang simpan API key hardcoded.
  - Output mutasi state (tugas/jadwal) wajib diverifikasi guardrail sebelum konfirmasi ke user.

---

## 5. Persistent SQLite WAL Storage
- File: `src/db.js`
- Alur: Simpan tasks, reminders, chat history, vault metadata, skills via native `node:sqlite` (`DatabaseSync`).
- Kontrak Tabu:
  - Wajib pakai Prepared Statements (anti SQL injection).
  - Mode WAL dilarang dimatikan (concurrency safe).
  - Kolom database baru wajib lewat migrasi aman tanpa drop table.

---

## 6. Proactive Scheduler & Reminders
- File: `src/scheduler.js`, `scheduler/crontab`
- Alur: Supercronic panggil tick tiap 1 menit via POST `/api/scheduler/tick` atau runner 15 detik.
- Kontrak Tabu:
  - Polling dilarang blocking event loop.
  - Pengingat terkirim wajib ditandai `is_completed = 1` agar tidak spam.

---

## 7. Compute Sandbox (`runner/`)
- File: `runner/server.py` (Python 3.12, PyMuPDF, OCR)
- Alur: Eksekusi kode berat, PDF parsing, OCR via HTTP sandbox terisolasi di port 8000.
- Kontrak Tabu:
  - Modul Node.js tidak boleh jalankan child_process berat langsung di container utama.
  - Akses runner wajib lolos sanitasi SSRF.

---

## 8. 2-Way Skills Sync & Crystallizer
- File: `src/skills_sync.js`, `src/crystallize.js`
- Alur: Sinkronisasi markdown file di folder `skills/` dengan tabel SQLite. Auto-crystallize skill baru setelah turn selesai.
- Kontrak Tabu:
  - Format skill harus markdown valid dengan frontmatter metadata.

---

## 9. Photo Logbooks & Google Sheets
- Files: `src/logbook.js`, `src/logbook-photo.js`, `src/google-sheets.js`, `skills/logbook_ipb.md`.
- Owner DM can create/select multiple logbooks; every book has its own spreadsheet file and CSV/evidence export. All spreadsheet files live in the configured Drive folder.
- User OAuth with `drive.file` owns newly created My Drive files; spreadsheet IDs persist per book. Existing shared-spreadsheet installations retain compatibility until a folder is configured.
- `#logbook` commands are deterministic in `src/commands.js`; natural language uses `manageLogbook` through the existing LLM flow.
- Contracts: persist original evidence/draft before analysis; never invent missing metadata; export only complete entries with the eight upstream columns and actual attachments.
- SQLite/Vault are authoritative. Sheets is a one-way monitoring copy; failed syncs retain dirty state and retry through the scheduler. No Google credentials or activity data in logs.


## 10. Dashboard Logbooks
- Owner-only read-only `/dashboard/api/logbooks` returns per-book counts, active status, sync metadata, and that book's spreadsheet link; entry contents and OAuth credentials are excluded.
- The Logbook table inherits existing dashboard components, typography, colors and responsive behavior; it refreshes every 20 seconds while visible and leaves keyboard focus intact.


## 11. Main branch CI/CD (Hermes)

John sekarang rilis lewat main
- Pushes to `main` run CI and automatically deploy the tested SHA if it is still main. Pull requests run CI. The **Deploy John Native** workflow also supports a manual status check and retry on `main`.
- The VPS SSH key is scoped to native check/deploy commands. The receiver confirms the selected SHA is still main and invokes the official native deployer from a temporary checkout in an external systemd user unit. The deployer handles its native tests, idle check, health check and rollback.
- See [native deployment](native/MANUAL_DEPLOY.md) for the one-time receiver setup.

## 12. Tool availability and turn recovery
- Hermes receives tool declarations scoped to the caller; MCP also rejects calls outside the turn's declared tools. Execution guards remain authoritative.
- Optional logbook metadata is omitted when unknown; provider enums never contain an empty string.
- Gemini search uses built-in Google Search through the existing gateway and key rotation. Other models use independent DuckDuckGo web search; Google failures can fall back to the independent route. Search results retain source URLs and empty results never become invented answers.
- `skills/internet-search/SKILL.md` guides non-Gemini research through `searchWeb` with `engine: web`, then `readUrl` for primary-source verification. Both tools remain available in groups without loading owner skills.
- Missing scoped notes return `found: false`. A completed response with failed tools is recorded as `warning`, distinct from a successful turn or fatal error.
- Hermes reserves its last provider call for final text. Incomplete turns can finalize verified local results or send an already staged image once, without replaying tools. Worker failures expose stable diagnostic codes, never exception text or credentials.

## 13. Owner-native coding workspace
- Explicit opt-in native Hermes tools are available only for authenticated owner DM turns. Terminal/file tools use a separate unprivileged SSH sandbox with persistent workspace and skills, no production data or Docker socket mounts.
- Native terminal/process, file read/write/patch/search, planning and skill management are allowlisted. Advanced opt-in adds owner sandbox browser, delegation, session search and project memory. Groups and other users keep their previous scope and budgets.
- Owner-native turns allow up to 20 provider calls / 10 minutes. Advanced sessions and memory persist in isolated agent-state storage; existing John notes remain authoritative personal memory. Process handles remain bounded to workers.
- Skill-factory and agentic-coding are seeded once; new native skills and assets persist. External publication requires the user's requested scope. See `docs/AGENTIC.md` for setup and operational limits.
- Owner host-administration requests use manageRemoteServer by intent, without requiring the words Hermes or VPS. Owner authorization and remote operator configuration remain required; ordinary coding stays in the native workspace.

## 14. Durable owner agent jobs
- Owner DM can start tasks, bounded multi-turn goals and cron jobs in WIB through manageAgentJobs or deterministic #agent commands. Job/session state persists in SQLite; worker restarts use expiring leases and inspect prior effects before continuing.
- Paused/cancelled jobs never auto-resume. Uncertain failures require attention; capacity failures retry. One background job at a time; no recursive job creation or recipient override.
- Advanced tools execute entirely in the unprivileged workspace, including browser Python. Checkpoints use native safe restore, language servers remain sandbox executables, and weekly curator archives only eligible agent skills without LLM consolidation.


## 15. Single Hermes conversation runtime
- Text, image/video/document and voice-note turns use Hermes. Attachment analysis is a scoped MCP tool with model tool calling disabled, never a second reasoning engine. Supported native video MIME types include WhatsApp MP4, WebM and 3GPP; common MOV/AVI/WMV aliases are normalized before analysis.
- Attachment IDs exist only within their turn. Maximum two attachments, 10 MiB each, two analysis calls and 12000 result characters; no raw media in bridge history or telemetry.
- Media is read once before Hermes chooses actions, using the same bounded analysis tool/cache and shared model budget. Current observations/transcription enter the latest user context; failed analysis ends honestly without backend/terminal diagnosis. Multimodal provider attempts allow up to 60 seconds within the original turn deadline; text retains 25 seconds. Verified observations are retained if agent finalization fails or invents an unavailable media backend.
- Background jobs cannot discover or execute direct messaging. New owner sessions exclude earlier automatically injected chat history while retaining stored/searchable sessions.
- Runtime settings normalize prior engine selections to Hermes; unavailable bridge configuration fails explicitly. Dashboard has no Legacy selector.
- Native tools remain owner-DM only. Verified server reports do not count as proof of personal-data mutations. Fast commands, model/key failover and SQLite ownership stay authoritative.


## Multi-user secretary amendment — 2026-11-08

Native `john_tasks` and `john_agenda` support every transport-admitted DM and
shared group scope. Each chat can manage only its own tasks/events/reminders;
background alerts are pinned to that chat. Restricted profiles use an internal
no-agent business cron capability without exposing generic cron, host tools or
owner data. Native cron remains the sole scheduler. Existing WhatsApp admission
allowlists remain unchanged. See `native/SECRETARY_FLOW.md`.


## Native short-list latency amendment — 2026-11-08

Exact admitted WhatsApp list requests (todo/tugas, acara/agenda, pengingat, and
combinations such as todo dan acara) use a native post-admission consumer. It
reads only authenticated chat-scoped business data and renders the existing
card/tree form in WIB without an LLM, host tools or history searches. Unrelated
or mutation requests retain the normal agent flow. Group mention/reply admission
and DM allowlists still apply. This does not restore the retired legacy # engine.

Up to eight recent rendered-list snapshots per chat retain visual-number/record
ID mappings for one hour; only an exact reply to the bot's list in that same chat
adds its mapping to context. Failed list reads return a bounded failure response
instead of probing files/backups or guessing database paths. Future agenda lists
exclude past one-shot events; recurring schedules remain visible.


## Sheets presentation amendment - 2026-11-10

Owner requested Sheets use message-send time in WIB and original chat text,
with no start/end/location/internal ID/status columns. Finance retains category
and nominal in separate columns. Original photo evidence is uploaded privately
to each user's files subfolder and linked from Sheets; text-only/manual entries
never reuse the historical vault_id placeholder as photo evidence. Existing
legacy finance Sheet1 is migrated in-place to Ringkasan; month tabs share the
new format. Removed columns and stale rows are cleared. Transport provenance
is captured before model rewrites, scoped to authenticated chat/user/message,
and cannot be supplied through model fields. SQLite/evidence and the separate
eight-column IPB CSV contract remain authoritative.

## Group quoted-author context - 2026-11-11

Native John persona context separates current sender, quoted group author and mention targets. Structured transport metadata and verified phone/LID mappings resolve contact names; missing names remain unknown. Quote authors contribute no permissions, private preferences or phone numbers. Current sender display labels remain unverified. See native/PER_MESSAGE_CONTEXT.md.

## Owner technical workflow candidate - 2026-11-11

`john_workflow` adds owner-DM-only durable technical jobs on native Kanban storage,
serial head blocking, steering, stage/effect evidence and explicit interrupted
resume after operator reconciliation. Native no-agent cron supervises separate
systemd build worker; business tools retain their existing writer/scheduler paths.
Source model default matches verified production Flash Medium; transport remains
default-only. Candidate is not deployed or live-WA accepted. Automatic success
attestation and safe automatic stagnation retry remain limited by independent
effect verification. See `native/WORKFLOW.md` for exact acceptance gates.

Self-update validation reports sanitized finding locations. A safely stopped
worker can repair eligible findings within its attempt budget. Public HTTPS
endpoint literals are checked separately from credentials. Low-risk changes
can retry a transient audit request once immediately. Both test suites, John's
audit, SHA-bound approval and the publish hook remain mandatory.

## Owner permission and recovery - 2026-12-28

- John asks for permission in the owner DM or authenticated Desktop session.
  `ya` allows one call. `batal` or five minutes of silence refuses it. Groups,
  other people and the default profile never get host tools.
- In the owner profile's `config.yaml`, each optional check defaults to `true`.
  Set an individual key to `false` to skip that prompt for an interactive owner.

  ```yaml
  john_permission_gate:
    uang: true   # spending money
    pesan: true  # messaging other people
    akses: true  # changing access or credentials
  ```

- Permanent deletion always requires permission, including mixed MCP actions.
  Any unknown key (including `hapus`), non-boolean value, malformed section or
  read failure keeps all checks enabled and logs a warning without config values.
  Cron and laptop calls retain all checks, including inside wrappers.
- The check reads command text. It prevents mistakes, not deliberate disguise: it cannot
  see inside a script file or name a button clicked by coordinates.
- A verified local snapshot is taken before every deployment, seven are kept.
- After five failed starts in five minutes a new release returns to the last healthy one
  and the owner gets a message. See `native/admin/README.md`.
