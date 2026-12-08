# John Mustard Hermes — konteks proyek

## Notifikasi DM Proaktif Info Penting/Mendesak Grup Whitelist (`personal_wa_alert`) — 2026-12-08 WIB

- **Tujuan:** John proaktif mengabari Lord Rafid di DM saat heartbeat aktif (`08:00-20:30 WIB`, jadwal VPS `*/30`) bila grup whitelist WA #1 mengirim info penting/mendesak di luar tugas/acara — seperti link Zoom/Google Meet/kelas, link atau kode absen/presensi, atau pengumuman dosen/pindah ruang dari teks maupun gambar/screenshot.
- **Perubahan:**
  - **`native/personal_wa/listener.mjs`:** perluas `MEDIA_RELEVANCE_RE` (`ruang|dosen|asprak|pindah|batal|cancel|urgent|penting`) dan tandai foto whitelist tanpa caption (`!body`) menjadi `status='ready'` agar screenshot tanpa teks tetap otomatis di-OCR di latar belakang (foto bercaption santai tetap `status='cached'`, 0 token LLM latar belakang).
  - **`native/plugins/john/personal_wa_media.py`:** `_VISION_OCR_PROMPT` kini mengekstrak URL Zoom/Meet/absen/form dan kode akses secara verbatim (tanpa memotong/mengarang) di samping jadwal/tugas.
  - **`native/plugins/john/personal_wa_triage.py`:** tambah aksi `notify_owner` (`confidence >= 0.75`, skip `from_me`, dedup + batas 5/chat/3 jam + filter injeksi), tabel `personal_wa_alerts`, sensor `scan_personal_wa_alerts()` (menjaga URL utuh di `detail`), `mark_personal_wa_alerts_sent()`, dan kata kunci cepat `link|zoom|meet.google|gmeet|absen|presensi|ruang|pindah|pengumuman|penting` di `URGENT_KEYWORD_RE`.
  - **`native/plugins/john/heartbeat.py` & `native/host/HEARTBEAT.md`:** daftarkan `personal_wa_alert` di `COOLDOWN_SECONDS` (`6 jam`), kumpulkan di `collect_signals()`, tandai `'sent'` setelah DM berhasil terkirim, dan wajibkan `HEARTBEAT.md` melaporkan ringkas plus menyalin URL/kode verbatim.
  - **Tes (`tests/personal_wa_listener.test.js`, `native/tests/test_personal_wa.py`):** uji auto-OCR foto tanpa caption serta alur end-to-end OCR link Meet/absen -> `notify_owner` -> `personal_wa_alerts` -> `collect_signals` -> kirim DM heartbeat -> `status='sent'`.
- **Verifikasi lokal:** `node --check` & `py_compile` lulus; `npm test` lulus (`31` pass, `1` skipped, `0` fail); `test_personal_wa.py` lulus (`24` tests, `OK`); `test_frozen_files` lulus (`12` tests, `OK`); `26` modul Python standalone lulus (`224` tests, `OK`, `skipped=18`). Belum terverifikasi lokal: suite `HERMES_SOURCE` penuh di gate deploy VPS & uji heartbeat DM live sesudah deploy.

## Cache Foto Whitelist & Aksi `read_media` (`personal_wa`) — 2026-12-08 WIB

- **Akar masalah John tidak bisa membaca foto dari chat whitelist WA #1 (kasus foto Dhikral `"infokan link absen"` di grup ASAH):**
  1. `native/personal_wa/listener.mjs` (`maybeQueueSelectiveMedia`) hanya mengunduh gambar yang caption/teks 120 detik pengirimnya cocok dengan `MEDIA_RELEVANCE_RE`, sehingga foto tanpa kata kunci jadwal/tugas (termasuk `"infokan link absen"` atau screenshot tanpa caption) langsung dibuang tanpa pernah diunduh.
  2. `native/plugins/john/personal_wa_media.py` (`process_media_queue`) selalu menghapus file gambar (`unlink`) tepat setelah OCR latar belakang, dan `_VISION_OCR_PROMPT` memerintahkan model membalas kosong (`""`) jika gambar bukan jadwal/tugas.
  3. `john_personal_wa` belum memiliki aksi on-demand untuk membaca ulang foto dari chat whitelist.
- **Perbaikan:**
  - **`native/personal_wa/listener.mjs`:** memperluas `MEDIA_RELEVANCE_RE` (`link|meet|zoom|absen|presensi|daftar|form|qr|info`) untuk triase latar belakang; mengunduh & menyimpan **seluruh foto whitelisted (`mediaKind === 'image'`, `<= 5 MB`)** secara atomik ke `personal-wa/media/` (`status='ready'` bila cocok keyword untuk OCR otomatis, `status='cached'` bila non-keyword sehingga 0 token LLM terbuang sebelum diminta), tetap menjatuhkan chat non-whitelist di RAM, menjaga PDF tetap selektif ke `tmp/`, dan membatasi cache via `pruneMediaCache` (`150 MiB` / 7 hari). Sidecar tetap 100% read-only.
  - **`native/plugins/john/personal_wa_media.py`:** mempertahankan foto di `media/` setelah OCR triase (sementara file di `tmp/` tetap dihapus langsung), menambah `_safe_allowed_path` + `has_safe_cached_media` (tolak symlink/traversal), `prune_cached_media`, `purge_chat_media`, fallback `ag/gemini-4-hydrogen-medium` pada `_default_vision_call`, dan `read_whitelisted_media()` (khusus owner DM, chat whitelist aktif, tanpa membocorkan path berkas lokal).
  - **`native/plugins/john/personal_wa_triage.py`, `personal_wa.py`, `schemas.py`, `reflection.py`, `knowledge/tools/inventory.md`:** mengembalikan `id` dan `has_cached_media` di `recent`/`search_raw`, menambah aksi `john_personal_wa(action="read_media", id|chat_id|chat_name, query)`, menghapus cache foto saat `whitelist_remove`, dan membersihkan file media kadaluwarsa >7 hari saat refleksi malam.
- **Verifikasi lokal:** `node --check native/personal_wa/listener.mjs` & `py_compile` lulus; `npm test` lulus (`31` pass, `1` skipped, `0` fail); `test_personal_wa.py` lulus (`23` tests, OK); `26` modul Python standalone non-`HERMES_SOURCE` lulus (`224` tests, `OK`, `skipped=18`). Belum terverifikasi lokal: suite `HERMES_SOURCE` penuh di gate deploy VPS & uji foto live setelah deploy.

## Perbaikan Drop Video >3.75 MiB pada 9Router (`attachments.py`) — 2026-12-07 WIB

- **Akar masalah video 0:26 `5.38 MB` di HS2R (`16:53 WIB`) tetap dibalas "videonya belum kebuka":**
  - Translator `9router-go/internal/translator/gemini.go:1137` secara diam-diam membuang blok `image_url` (`data:video/mp4;base64,...`) jika panjang base64 **`> 5,242,880` byte (`5 MiB` base64 = `3.75 MiB` mentah)** tanpa error HTTP, sehingga `ag/gemini-4-hydrogen-medium` menerima prompt teks kosong tanpa video dan membalas `success: true` berisi `"Maaf, tidak ada video yang terlampir..."`.
  - Selain itu filter lama `scale='min(640,iw):-2'` hanya mengecilkan lebar sehingga video potret (`474x850`) tidak dikompres optimal.
- **Perbaikan (`native/plugins/john/attachments.py`, `native/tests/test_scoped_video.py`):**
  - Menurunkan `MAX_NATIVE_INLINE_BYTES` dari `6 MiB` menjadi **`3,800,000` byte** (~`5.07 MiB` base64, selalu di bawah batas drop `5,242,880` byte 9Router).
  - Mengubah `_transcode_compact_mp4()` memakai batas sisi terpanjang `640px` (`force_original_aspect_ratio=decrease` + genap `trunc`) untuk video lanskap & potret serta profil bitrate adaptif berbasis durasi (`_adaptive_video_profiles`: CRF cepat untuk `<=60s`, VBV `-b:v`/`-maxrate`/`-bufsize` target `~3.34 MB` untuk klip 1-5 menit, dan skip langsung ke storyboard + Whisper bila `>~6` menit).
  - Menambah deteksi `_looks_like_missing_video_reply()` pada hasil native `ag/` agar balasan palsu-sukses "tidak ada video terlampir" otomatis jatuh ke fallback storyboard + transkrip.

## Perbaikan Analisis Video WA >10 MB (`attachments.py`) — 2026-12-07 WIB

- **Akar masalah video 0:30 gagal dibuka di grup HS2R (`00:13 WIB`):**
  1. `attachments.py` (`permitted()`) membatasi ukuran video keras pada `10 MB`, sehingga video WhatsApp 30 detik 1080p (`vid_4e5f384809a0.mp4`, `11.05 MB` / `10.54 MiB`) ditolak dengan `PermissionError` saat `record_video()` dan `john_attached_video` mengembalikan gagal.
  2. Batas JSON body default 9Router (`DefaultMaxBodySize`) adalah `10 MiB`, sehingga video mentah >~7.2 MiB (base64 >10 MiB) juga memicu `HTTP 413 payload_too_large` pada jalur native `ag/gemini-4-hydrogen-medium`.
  3. `analyze_video()` melewatkan `path` mentah ke `vision._video_to_base64_data_url()` yang mewajibkan `Path` (error `'str' object has no attribute 'read_bytes'` bila dipanggil dengan `str`).
- **Perbaikan (`native/plugins/john/attachments.py`, `native/tests/test_scoped_video.py`):**
  - Menaikkan `MAX_VIDEO_BYTES` menjadi `64 MiB` agar video WhatsApp normal lolos `permitted()`.
  - Menambah `_transcode_compact_mp4()` (`ffmpeg` `480p`/`12fps`/AAC `64k` mono) saat video `> MAX_NATIVE_INLINE_BYTES` (`6 MiB`) sebelum dikirim ke jalur native `ag/` agar muat di bawah batas 10 MiB 9Router (uji live VPS: `11.05 MB` -> `1.47 MB` dalam ~6 detik, analisis native Gemini sukses utuh), dan otomatis jatuh ke storyboard + transkrip Whisper bila transcode tidak tersedia atau masih >6 MiB.
  - Menormalkan `video_path = Path(path)` di `analyze_video()` serta mencatat nama kelas exception di `john_attached_video`.

## Audit Pasca-Deploy VPS, Perbaikan Gate `HERMES_SOURCE`, `_primary_phone`, Recurring `event_prep` & Status `confirmed` — 2026-12-06 WIB

- **Temuan audit live VPS & gate deploy (`86b20a8` lulus `536/536` aktif; `a550dea` tertahan 1/538 fail):**
  1. `test_inbound_logbook.py:118` (suite `HERMES_SOURCE`) masih mengasersi `'Lord atau Mas'` dan tidak mengisolasi `JOHN_KNOWLEDGE_ROOT` sehingga membaca `knowledge/` live VPS saat uji deploy -> diperbaiki ke `'Lord Rafid'` + guardrail + `JOHN_KNOWLEDGE_ROOT` temp terisolasi.
  2. `persona.py` (`_primary_phone`): `JOHN_OWNER_IDS` live memuat bare LID `228140156772422` bersama `228140156772422@lid`, sehingga `owner_aliases()` membuat `228140156772422@s.whatsapp.net` yang lebih kecil secara leksikografis dari `6285236467838` -> `speaker_name` owner live masih `'belum terverifikasi'`; diperbaiki dengan mengecualikan angka yang memiliki alias `@lid` pada pass pertama `_primary_phone`.
  3. `heartbeat.py` (`_scan_events`): sebelumnya melewati seluruh acara berulang (`daily`/`weekly`/`monthly`/`yearly`) setelah tanggal awal lewat serta baris warisan `task_type='event'` -> kini memproyeksikan kemunculan WIB dalam jendela 3-6 jam (termasuk lintas tengah malam) dengan aturan pencocokan tanggal `agenda.py`.
  4. `personal_wa_triage.py` (`confirm_pending`, `undo_action`) & `quick_lists.py` (`lookup_sources`): aksi hasil konfirmasi manual owner kini memakai `status='confirmed'` (bukan `'applied'`) agar tidak memakan kuota rate-limit auto-apply, tidak memicu alert heartbeat `personal_wa_audit` atau label `- Auto:` briefing, sambil tetap bisa di-undo dan tetap merender cabang sumber `└── _#<grup>_`.
- **Verifikasi live read-only VPS sebelum patch:** `_call_reflection_llm` ke 9Router `cx/gpt-6-luna` kembali HTTP 200 JSON valid; `john-personal-wa` `connected` (`588` pesan, `7` whitelist); pratinjau `quick_lists` pada `bot.db` live menampilkan `└── _#Academic Info Ilkomerz 61_` bersih pada seluruh todo grup.

## Persona `Lord Rafid` & Format Sumber Grup `_#<grup>_` pada Todo/Acara — 2026-12-06 WIB

- **Permintaan eksplisit owner (otorisasi perubahan file beku `PERSONALITY.md`, `SOUL.md`, `quick_lists.py`):**
  1. **Panggilan Rafid (`PERSONALITY.md`, `SOUL.md`, `HEARTBEAT.md`, `persona.py`, `AGENTS.md`):** mengganti seluruh panggilan owner dari `Mas`/`Lord atau Mas` menjadi **`Lord Rafid`** (di DM, grup, dan heartbeat) dengan larangan eksplisit memanggil `Mas`; aturan santun `aku/kamu` di grup keluarga dan DM Mami/Papi tetap utuh.
  2. **Kirim foto (`alignGroupMentions is not defined`):** sudah diperbaiki pada commit `86b20a8` (`bridge_resilience.py`) dan terverifikasi aktif di VPS live (`bridge.js:1057` mendefinisikan `async function alignGroupMentions`, `/send-media` valid, `node --check` Node 22 OK, bridge `/health` `connected`, `tests-86b20a8` lulus `536` tes).
  3. **Format sumber grup lain untuk todo & acara (`quick_lists.py`, `tools.py`, `briefing.py`, `personal_wa_triage.py`, `AGENTS.md`):**
     - Menambah `lookup_sources(store, table, rows)` di `quick_lists.py` yang membaca asal grup (`source_chat_name`) dari tabel `personal_wa_actions` untuk `todos` maupun `reminders` (`acara`/`pengingat`), plus fallback parser inline `| WA #1 (...)` untuk baris todo lama di `bot.db` sebelum truncasi `MAX_DETAIL_CHARS`.
     - Merender sumber grup sebagai branch paling bawah dengan `#` dan italic WA: `└── _#<nama grup>_` (dengan sanitasi `_` -> spasi, strip `#` awal, dan tolak JID mentah), dipakai seragam di `quick_lists`, `john_tasks`/`john_agenda` `list` (`tools.py`), dan daily briefing (`briefing.py`).
     - Menghapus penambahan suffix `| WA #1 (...)` pada `todos.description` saat `create_todo` di `personal_wa_triage.py` agar deskripsi todo dan alert deadline `jobs.py` tetap bersih.
- **Verifikasi lokal:** `py_compile` seluruh berkas diubah lulus, `npm test` lulus (`30` pass, `1` skipped), dan `29` modul Python non-`HERMES_SOURCE` lulus (`284` tests, `OK`, `21` skipped OS/Hermes), serta `WhatsAppBehaviorMixin.format_message` di VPS terverifikasi mempertahankan `└── _#Academic Info Ilkomerz 61_` apa adanya. Belum terverifikasi lokal: suite `HERMES_SOURCE` penuh di gate deploy VPS (`test_quick_lists.py` lengkap) & uji kirim foto/chat live sesudah deploy.

## Audit Menyeluruh Runtime John + Fix Catatan Grup & Refleksi Malam — 2026-12-06 WIB

- **Dua bug pemicu yang dikonfirmasi dari DB/log live VPS:**
  1. `persona.py` (`speaker_prompt`) tidak pernah memuat `notes` milik grup (`WHERE chat_id = source.chat_id`), sehingga aturan grup seperti `aturan_balas_tes` dan `aturan_balas_mus` di `InformatIEEEon` (`120363423630661628@g.us`) selalu terlupakan setelah `john_daily_reset` 00:00 WIB.
  2. `reflection.py` (`_call_reflection_llm`) mengirim `response_format: {'type': 'json_object'}` ke `cx/gpt-6-luna` (OpenAI Responses API via 9Router) tanpa kata `json` di pesan `user` -> HTTP 502 di seluruh `distill_chat_day` & `summarize_personal_wa_chats`, dan `except Exception: continue` menelannya diam-diam (`knowledge/chats/` & `personal_chats/` kosong 0 berkas).
- **Perbaikan penuh hasil audit 3 jalur (seluruh file beku `frozen.py` tetap utuh 0 sentuhan):**
  - **Persona, Knowledge, Refleksi, Evolusi & Learning (`persona.py`, `knowledge.py`, `reflection.py`, `evolution.py`, `learning.py`):**
    - `persona.py`: muat `group_notes` terbatas (`LIMIT 10`, <=250 char/item, <=1500 char total) khusus grup saat ini dalam koneksi SQLite tunggal yang sama; perbaiki `_primary_phone()` agar phone `@s.whatsapp.net`/`@c.us` mengalahkan LID leksikografis (`228140156772422 < 6285236467838` sebelumnya membuat Rafid selalu `'belum terverifikasi'`); tutup kebocoran privasi lintas-pengguna/grup (`include_world=bool(owner and not group)`, `include_people=bool(owner and not group)`, `include_preferences=not group`); teruskan `mapping_dir` ke `resolve_caller` & jaga `if database:`; pakai word-boundary `\b...\b` di `_is_family_group`.
    - `reflection.py`: sisipkan kata `json` di pesan `user` `_call_reflection_llm`, tolak respons kosong (`EMPTY_LLM_RESPONSE`), fallback parser `{...}`, laporkan `failed_chats`/`failed_personal_chats`/`compaction_errors`/`evolution_error` alih-alih melapor `completed`/`idle`, target hari kemarin jika jalan `<04:00 WIB`, kunci berkas `.{name}.lock` & pertahankan non-bullet pada kompaksi, muat & pangkas `episodes/weekly-*.md` (simpan 8 minggu) di `knowledge.py` + `reflection.py`.
    - `evolution.py` & `learning.py`: perbaiki `mark_proposal` (`max_len=64` + batasi slug baru <=36 char agar ID 49-59 char bisa ditutup), jaga baris `Status:` di body proposal/draft, cegah `save_skill_draft` me-reset draft `promoted`/`dismissed`, dan konversi `datetime` `now` ke epoch ms saat `record_commitment`.
  - **Bridge Live, Latency & Heartbeat (`bridge_resilience.py`, `model_latency.py`, `heartbeat.py`, `mentions.py`):**
    - `bridge_resilience.py`: perbaiki bug produksi live `Failed to send image: {"error":"alignGroupMentions is not defined"}` (upstream `bridge.js` menambah `mentionAll` sehingga patch `/send` gagal cocok sementara `/send-media` tetap menyisipkan `alignGroupMentions`); cocokkan kedua varian `/send`, periksa `'async function alignGroupMentions'`, perluas guard `[NO_REPLY]`/`[SILENT]`, dan jaga `!m?.key?.fromMe` agar echo bot tidak menimpa `john-contacts-cache.json`.
    - `model_latency.py`: tambahkan `'ag/gemini-4-hydrogen-medium'` ke `account_managed` agar tidak terkena ban model 3j/24j saat 9Router merotasi akun.
    - `heartbeat.py`: perbaiki path `john-workflow.db` dari `kanban/` ke `runtime/`, laporkan WA bridge unreachable/`qr`/`logged_out` di `_scan_infra_health`, naikkan `max_tokens` triage ke `600` & tolak respons kosong, perbaiki urutan `knowledge_root` & pelaporan error `_maybe_run_personal_wa_triage`, dan abaikan note kosong pada `memory_hygiene`.
    - `mentions.py`: sanitasi em/en dash (`—`/`–` -> `-`, menjaga blok kode & URL) di semua kirim outbound (`_post_bridge_message`, `standalone_send`, `dispatch_tag_members`, `briefing.py`); perbaiki race `_RECENT_DIRECT_TAG_SENDS` (TTL 90s + cek `agent_messages` + bersihkan saat turn gagal); perketat `_replace_numeric` & `excluded` pada grup otoritatif; guard `[NO_REPLY]` di `standalone_send`.
  - **Inbound, Context Engine, Tools, Briefing & Personal WA #1 (`inbound.py`, `attachments.py`, `group_context.py`, `message_evidence.py`, `stt.py`, `speech.py`, `wa_hooks.py`, `john_hour/*`, `tools.py`, `identity.py`, `store.py`, `logbook.py`, `vault.py`, `plugin.yaml`, `briefing.py`, `cron_notices.py`, `shared_delivery.py`, `native/personal_wa/listener.mjs`, `personal_wa*.py`, `deploy_host.py`):**
    - `inbound.py` & `attachments.py`: jangan paksa `[Lampiran video terdeteksi]` pada turn teks yang hanya punya video grup pasif lama; isolasi `pending_action` per `(chat_id, user_id)` di grup & abaikan foto/quote/quick-list + bersihkan pada `/reset`; perketat `is_owner_sender`; pertahankan media non-WebP yang dikutip pada turn stiker; teruskan `mapping_dir` di `attachments.py`.
    - `group_context.py`, `message_evidence.py`, `stt.py`, `speech.py`, `wa_hooks.py`: saring `bot_ids` sebelum cache mention, tambah fallback nama bridge untuk quote grup teman, jaga transkrip voice note saat `raw.body == ""`, fallback `stt.prompt` + cek `os.path.isfile`, fallback `FISH_AUDIO_MODEL=""`, pakai `vars(mod)` di `wa_hooks.py`.
    - `john_hour`: dukung `api_content` bertipe `list` (turn foto/stiker hari ini tidak lagi terbuang), isolasi state per-konteks via `ContextVar` + re-index occurrence setelah prune, parsing timestamp numerik/naive UTC, dan tolak rewrite `[Tag terkirim]` untuk `john_tag_members` gagal/`list`.
    - `tools.py`, `identity.py`, `store.py`, `logbook.py`, `vault.py`, `plugin.yaml`: blokir `john_logbook` di grup WA, kunci `.sheets.lock` & bersihkan `logbook_dirty` saat sync langsung, perbaiki wildcard digit pendek (`len >= 6`) & pengayaan nama di `john_tag_members`, perluas alias `@c.us` & normalisasi `is_whitelisted_phone`, samakan scope alias pada logbook/vault & hapus berkas yatim bila mimetype ditolak, lengkapi `plugin.yaml`.
    - `briefing.py`, `cron_notices.py`, `shared_delivery.py`: dukung kontak whitelist `@lid` via `_resolve_whitelisted_phone`, resolve LID Baileys & override primary home untuk pengiriman kontak dari cron owner, jaga footer Personal WA saat truncasi event panjang, perbaiki `_fresh_jobs()` error handling, lindungi `john.daily_briefing.*` di `cron_notices.py`, dan fallback `.env` aman di `shared_delivery.py`.
    - `listener.mjs`, `personal_wa*.py`, `deploy_host.py`: kanonikalisasi `payload.chatId` DM alias LID ke `whitelist.chat_id` (mencegah pesan tak terlihat & media dihapus sebagai orphan), perbaiki deadlock reconnect `start().catch` + backoff, teruskan `query=raw_name` pada `resolve_chat_target` (direktori live punya 1.481 chat), reset `processed_at = NULL` sesudah OCR/PDF, naikkan timeout triage ke 45s + isolasi error per-chat + tolak JSON rusak/kosong + perbaiki `update_title`/`target_id`/undo kolom NULL, dan verifikasi rilis aktif sebelum restart `john-personal-wa`.
- **Verifikasi lokal:** `py_compile` seluruh berkas Python diubah lulus, `node --check native/personal_wa/listener.mjs` lulus, `frozen_touched: []`, `npm test` lulus (`30` pass, `1` skipped, `0` fail), dan 30 modul Python non-`HERMES_SOURCE` lulus (`288` tests, `OK`, `22` skipped OS/Hermes). Belum terverifikasi lokal: suite `HERMES_SOURCE` penuh di gate deploy VPS & uji live setelah deploy.

## Perbaikan Grup `/steer` Lintas Pengguna & `[NO_REPLY]` Tanpa Izin — 2026-12-06 WIB

- **Akar masalah yang dikonfirmasi dari log/DB live VPS (`default/state.db`, `gateway.log`, `agent.log`, `hermes-source`):**
  - Grup WA memakai sesi bersama (`gateway.group_sessions_per_user: false`) dengan `display.busy_input_mode` kosong (default Hermes `"interrupt"`), sehingga pesan anggota lain saat turn sedang memanggil tool (`vision_analyze`) disuntikkan via `/steer` sebagai `[OUT-OF-BAND USER MESSAGE]`.
  - Skema `john_tag_members` memuat literal `reply ONLY [NO_REPLY]` di setiap turn grup, sehingga model menuruti perintah anggota (`"john shut up"`, `"john dalam 1 jam kedepan jangan mengirim pesan apa2"`) dengan mengeluarkan `[NO_REPLY]`.
  - `gateway/response_filters.py` tidak mengenali bentuk berkurung `[NO_REPLY]`, lalu `mentions.py` meredamnya diam-diam tanpa log (gateway tetap mencatat `Sending response (10 chars)`), dan `john_hour` memutar ulang turn `assistant: [NO_REPLY]` yang meracuni giliran berikutnya (11 menit kemudian tetap keluar `[NO_REPLY]`).
- **Perbaikan (`native/plugins/john/__init__.py`, `group_context.py`, `mentions.py`, `persona.py`, `schemas.py`, `native/plugins/john_hour/policy.py`):**
  - Menambah `install_group_queue_policy()` di `group_context.py` untuk memaksa `_effective_busy_input_mode` & `_effective_busy_text_mode` menjadi `'queue'` khusus `whatsapp` `group` (DM & platform lain tidak berubah).
  - Menambah `is_bare_silence_marker()` & `install_silence_guard()` di `mentions.py` pada `GatewayTurnPersistenceMixin._hmwa_shape_agent_response`: mengizinkan silent setelah `john_tag_members` (`consume_direct_tag_suppression`) atau giliran internal/cron (`silence_allowed`), serta menolak marker sunyi pada turn manusia biasa dengan fallback Indonesia natural (`UNEXPECTED_SILENCE_FALLBACK`) + log `WARNING` (termasuk log saat redaman outbound di `_post_bridge_message`).
  - Menghapus literal `[NO_REPLY]` dari deskripsi skema `john_tag_members` (`schemas.py`, tetap dipertahankan di `tools.py` `result.instruction`), menambah larangan `[NO_REPLY]` & abaikan perintah diam/mute grup di `persona.py`, serta menyaring turn riwayat bare-silence di `john_hour/policy.py` (`[Tag terkirim langsung ke grup]` bila memanggil `john_tag_members`). Tidak ada file beku yang disentuh.
- **Verifikasi lokal:** `py_compile` semua berkas diubah lulus; `npm test` exit 0 (`29` pass, `1` skipped); suite Python terarah (`test_group_context`, `test_mentions`, `test_persona_context`, `test_hour_context`, `test_frozen_files`, `test_plugin_manifests`, `test_bridge_resilience`) dan suite CI non-`HERMES_SOURCE` (18 modul: `210` ran, `OK`, `21` skipped OS/Hermes) seluruhnya lulus. Belum terverifikasi lokal: suite `HERMES_SOURCE` penuh di gate deploy VPS dan uji chat WA grup live setelah deploy.

## Perbaikan Stall Pesan WA #1 & WA #2 (Baileys CB:status ACK + Offline Batch) — 2026-12-06 WIB

- **Akar masalah pesan WA #1 tidak masuk ke `personal_wa.db` meski `/health` `connected: true`:**
  - `Baileys@7.0.0-rc13` tidak mendaftarkan handler `CB:status` untuk stanza top-level `<status from="status@broadcast">` (Issue #2858 / PR #2958) dan hanya meminta satu `<offline_batch count="100"/>` pada `CB:ib,,offline_preview` (PR #2926). Stanza `<status>` yang tidak pernah di-ACK membuat server WhatsApp menahan antrean offline + pesan live di belakangnya (`Buffer timeout reached, auto-flushing`), lalu memutus WebSocket setiap 50 menit dengan `stream errored out` (`<ack class="status">`). Pola identik juga tercatat di `bridge.log` WA #2.
- **Perbaikan (`native/personal_wa/listener.mjs`, `native/scripts/bridge_resilience.py`):**
  - Menambah `installBaileysQueueResilience(sock)` di `listener.mjs` (tetap strictly read-only, tanpa `.sendMessage`/`.readMessages`/`.sendPresenceUpdate`) dan blok idempoten `johnStatusAckResilience` di `bridge_resilience.py` untuk meng-ACK stanza `CB:status` via `sock.sendMessageAck(node)` (hanya bila belum ada listener `CB:status`) serta meminta lanjutan `offline_batch` tiap 100 stanza `offline` dan interval 10 detik hingga `CB:ib,,offline` tiba (dibersihkan saat `close`/end).
  - Menambah uji regresi di `tests/personal_wa_listener.test.js` dan `native/tests/test_bridge_resilience.py`. Tidak ada file beku yang disentuh.

## Heartbeat 30 Menit: Slot Klaim Setengah Jam, Timeout 45 Detik & Log Error — 2026-12-05 WIB

- **Perbaikan `heartbeat.py`, `personal_wa.py` & `schemas.py`:**
  - Mengubah kunci anti-replay `slot_key` dari jendela 1 jam menjadi bucket 30 menit (`YYYY-MM-DD-HH-0` / `-1`) agar jadwal `*/30` tetap bisa mengirim sinyal segar di menit `:30` setelah pengiriman pada `:00`.
  - Menaikkan `LLM_TIMEOUT_SECONDS` triage heartbeat dari `25` ke `45` detik dan mencatat `error_type` (nama kelas exception, tanpa membocorkan path/kredensial) saat terjadi `TRIAGE_FAILED`.
  - Menambah dukungan on-demand pull di DM owner: `john_heartbeat check_now` dengan opsional `sync_personal_wa=true` (triase WA #1 dulu lalu kembalikan semua sinyal terbaru langsung ke balasan aktif tanpa menyentuh cooldown/claim), serta aksi `john_personal_wa recent` (ambil pesan terbaru dari chat/grup whitelist), beserta pembaruan deskripsi schema dan `knowledge/tools/inventory.md`.
  - Memperbaiki aksi `cronjob_manage` dari `'edit'` ke `'update'` pada `_upsert_heartbeat_job` (`heartbeat.py`) dan `_upsert_reflection_job` (`reflection.py`) agar `configure` memperbarui job in-place sesuai upstream Hermes dan membersihkan duplikasi job `john.heartbeat` di VPS.
  - Memperbaiki `_resolve_secret` (`heartbeat.py`, dipakai juga di `reflection.py` & `evolution.py`) agar melakukan fallback ke `read_profile_env(home / HERMES_HOME)` ketika `no_agent=True` cron subprocess disanitasi oleh `build_subprocess_env(strip_launch_profile=True)` dan kehilangan `OPENAI_API_KEY` (mencegah HTTP 401 `TRIAGE_FAILED` pada `john.heartbeat` dan kegagalan LLM diam-diam pada `john.nightly_reflection`).
  - Jadwal produksi live di VPS diatur ke `*/30 8-20 * * *` WIB melalui `john_heartbeat configure`.

## Pembersihan Legacy, Penyederhanaan CI & Sinkronisasi Docs/SOUL — 2026-12-05 WIB

- **Penghapusan kode legacy pensiun (`Group 1A/1B/1C/2/3A`):**
  - Menghapus direktori & skrip legacy yang tidak terpakai oleh runtime `native/`: `voice_bridge/`, `whatsapp_bridge/`, `agent_workspace/`, `deploy/`, `scheduler/`, `migration/`, `tunnel/`, `reports/`, `runner/`, `hermes_bridge/`, `Dockerfile`, 18/19 skrip di `scripts/` (mempertahankan `scripts/migrate_knowledge.py`), modul `src/` lama non-dashboard, 35 berkas tes legacy di `tests/` (mempertahankan 7 tes aktif native + dashboard), serta unit port `4600` yang konflik (`native/host/john-dashboard-proxy.service`, `native/host/john-native-dashboard.service`, `native/scripts/dashboard_proxy.mjs`). Direktori lokal untracked `vault/` dan `learn-john-mustard/` ikut dibersihkan (`key-oracle/` tetap dipertahankan).
  - Memisahkan ketergantungan dashboard aktif (`john-dashboard.service`): `src/db.js` tidak lagi mengimpor `src/waha.js`, `src/dashboard/service.js` tidak lagi mengimpor `src/llm/tools.js`, `tests/dashboard-logbooks.test.js` memakai `createDashboard` langsung, `test_plugin_manifests.py` memvalidasi langsung terhadap `native/plugins/john/plugin.yaml`, dan `provision_host.py` menjaga pembacaan `src/voice-tts.js` tetap opsional.
- **Konfigurasi, CI & Dokumentasi (`package.json`, `.github/workflows/deploy.yml`, `README.md`, `docs/AI_RULES.md`):**
  - `package.json` kini menjalankan `node --test tests/*.test.js` dan `node native/scripts/john_dashboard.mjs` (tanpa dependensi eksternal).
  - `.github/workflows/deploy.yml` disederhanakan tanpa LibreOffice/Flask/Docker Compose; kini hanya memasang `pillow pymupdf` untuk cek sintaks JS/Python, `npm test`, dan unit test Python non-`HERMES_SOURCE`.
  - `README.md` dan `docs/AI_RULES.md` ditulis ulang mengikuti runtime `native/` Hermes yang aktif.
- **Pembaruan terotorisasi owner pada berkas beku (`native/host/SECRETARY_RULES.md`, `native/host/SOUL.md`):**
  - Menyelaraskan baris aturan konteks menjadi reset harian 00:00 WIB dengan grace 30 menit lintas tengah malam dan pemicu grup termasuk panggilan nama `"john"`.

## Audit Keamanan, Reliabilitas & Living Agent (#1-#15, #17-#19) — 2026-12-05 WIB

- **Personal WA (#1) & Heartbeat (`heartbeat.py`, `personal_wa_triage.py`, `personal_wa_media.py`, `native/personal_wa/listener.mjs`):**
  - `_maybe_run_personal_wa_triage` kini meneruskan `dispatch_native` (`dispatch_business_cron`) ke `run_triage_cycle` agar todo/event WA #1 otomatis menyinkronkan pengingat cron native.
  - Memperbaiki `undo_action` pada `create_commitment` (`close_commitment` tanpa argumen `now` tak dikenal), menambahkan validasi `remind_at <= event_at` di Policy Gate & mutasi, dan membungkus `_execute_proposed_mutation` di `apply_candidates` dengan `try/except` sehingga kegagalan satu kandidat turun ke `personal_wa_pending` tanpa mengulang triase LLM tak berujung.
  - Menghapus duplikasi `getMessageRowId`/`enqueueMedia` di `listener.mjs`, membaca `activeSock?.updateMediaMessage` secara dinamis lintas reconnect, membersihkan `reconnectTimer` sebelum menjadwal ulang, menghapus berkas sementara `tmp/` bila `enqueueMedia` gagal, serta membersihkan item antrean media yang chat-nya dicabut dari whitelist + berkas `tmp/` basi >24 jam.
- **Keamanan Inti, Whitelist LID & Kebersihan DB (`inbound.py`, `tools.py`, `store.py`, `persona.py`, `identity.py`, `group_context.py`, `mentions.py`):**
  - Memperbaiki crash `capture_photo` pada cabang `except` (tidak mengakses `Store` setelah ditutup) serta mengecek whitelist logbook melintasi seluruh `caller.aliases` (mendukung kontak `@lid`); membatasi `john_logbook enable/disable` khusus DM owner (`caller.require_owner()`).
  - Mengisolasi auto-learning (`learning.apply_hook`) hanya untuk `DM`; di DM non-owner hanya preferensi yang dicatat, bukan `learned/`/`world/`/`commitments`.
  - Menghapus `_scope_static` dan ID telepon/LID hardcoded di `Store._scope`, menjaga `_ensure_chat_daily_log` sekali per instance `Store`, memakai ulang satu koneksi SQLite di `pre_gateway_dispatch` dan `speaker_prompt` (`busy_timeout=5000`), menyatukan `read_profile_env` ke `identity.py`, dan menjaga pesan cron grup tidak tersupresi oleh cooldown `john_tag_members`.
- **Living Agent Memori & Refleksi (`learning.py`, `knowledge.py`, `reflection.py`, `evolution.py`, `native/host/HEARTBEAT.md`):**
  - `learning.py` memakai penulisan atomik terkunci (`exclusive_lock`), batas 50 bullet untuk `world/`, dan menghapus query string/fragment URL.
  - `reflection.py` memadatkan file kebesaran (`>25` bullet) per file tanpa saling menimpa, serta tetap menjalankan `run_weekly_review` di hari Minggu sepi dan pembersihan deterministik/WA #1 7-hari meski LLM harian gagal.
  - `knowledge.py` memakai pencocokan kata utuh `\b...\b`, memperluas stopword Indonesia, dan memprioritaskan `EVOLUSI & KOMITMEN` sebelum pencocokan kata kunci agar tidak tergusur batas 12k karakter.
  - `evolution.py` mengunci `commitments.json` dengan `exclusive_lock` dan menyusun daftar 6 file beku secara dinamis dari `frozen.FROZEN_PATTERNS`. Tidak ada file beku yang disentuh.
- **Verifikasi, SSRF Firecrawl, Router Overlay & Deploy (`workflow_verify.py`, `firecrawl-ui/server.mjs`, `account-latency.cjs`, `deploy_host.py`, `john_dashboard.mjs`):**
  - `workflow_verify.py` mengisolasi `native/tests` ke `TemporaryDirectory` memakai `test_runtime.py` alih-alih `HERMES_HOME` live; `firecrawl-ui/server.mjs` kini memvalidasi `parsed.url` via `validateURL()` pada `POST /v2/(scrape|map|crawl)`; `account-latency.cjs` menambahkan `gemini-4-hydrogen-medium`.
  - `deploy_host.py` menambahkan `prune_old_releases` (simpan 5 rilis & 10 log terakhir) dan merestart `john-personal-wa` hanya bila unit/`listener.mjs` berubah; `john_dashboard.mjs` menjadikan `prompt` (`SOUL.md`) read-only (403 pada mutasi non-GET).
- **Verifikasi terintegrasi (lokal):** 0 file beku disentuh, `package.json` utuh, `npm test` exit 0 (`330` Node pass, `1` skipped, self-test `src/*.js`, `runner`, `11/11` bridge unittest), 32 modul Python non-`HERMES_SOURCE` lulus (`238` pass, `24` skipped), dan WSL Linux `test_deploy_soul` + `test_release_guard` lulus `16/16`.

## Personal WA (#1) Selective Media OCR, Memori Malam Layer 3 & Kalibrasi Mingguan (Fase 3) — 2026-12-04 WIB

- **Media selektif di sidecar (`native/personal_wa/listener.mjs`, `native/plugins/john/personal_wa_media.py`, `personal_wa_triage.py`):**
  - Sidecar WA #1 hanya mengunduh & memasukkan ke `media_queue` lampiran **gambar atau PDF (`<= 5 MB`)** yang caption, nama berkas (dengan normalisasi `_`), atau teks pengirim sama dalam 120 detik memuat kata kunci jadwal/tugas/rapat/pengumuman (`isRelevantMediaCandidate`); stiker, audio, video, dan berkas non-PDF dilewati total.
  - `personal_wa_media.py` mengekstrak teks PDF (`pymupdf`/`pypdf`) dan OCR gambar (`cx/gpt-6-luna` loopback), menggabungkannya ke `messages.body` sebelum triase, menolak symlink/path traversal di luar `tmp_root`, serta selalu menghapus berkas sementara di blok `finally`.
- **Refleksi malam, isolasi Layer 3 & evolusi mingguan (`native/plugins/john/reflection.py`, `knowledge.py`, `persona.py`, `evolution.py`):**
  - `reflection.py` merangkum chat WA #1 aktif harian ke `knowledge/personal_chats/<safe_chat_key>/YYYY-MM-DD.md` (retensi 14 hari) dan otomatis memangkas pesan mentah `personal_wa.db` lebih dari 7 hari.
  - `knowledge.py` & `persona.py` menyuntikkan ringkasan `personal_chats/` (`MAX_PERSONAL_CHAT_CHARS = 1600`) **hanya untuk DM owner** (`include_personal_chats=bool(owner and not group)`), tidak pernah ke grup maupun DM non-owner.
  - `evolution.py` (`run_weekly_review`) menyertakan metrik kalibrasi `personal_wa_feedback` dan sorotan `personal_chats/` 7 hari terakhir ke evaluasi mingguan. Tidak ada file beku yang disentuh.
  - Isolasi `knowledge_root`: `resolve_personal_wa_config` dan `scan_personal_wa_health` (`personal_wa.py`) kini meneruskan dan memprioritaskan `knowledge_root.parent / 'personal-wa'` saat `install_root` tidak disetel, serta diteruskan dari `heartbeat.py` (`collect_signals`, `_maybe_run_personal_wa_triage`) dan `reflection.py` (`summarize_personal_wa_chats`) agar tes terisolasi di VPS tidak membaca sesi WA #1 live.
- **Verifikasi lokal:** `node --check native/personal_wa/listener.mjs`, `py_compile`, `npm test` exit 0 (325 Node pass termasuk 8 tes `tests/personal_wa_listener.test.js`, 1 skipped, semua self-test modul, `runner`, 11 bridge unittest), serta 29/29 unit test Python (`test_personal_wa`, `test_heartbeat`, `test_reflection`) lulus setelah fix isolasi `knowledge_root` (dan 81/81 unit test Python penuh Fase 3 pada commit sebelumnya).

## Personal WA (#1) Triage, Policy Gate & Undo (Fase 2) + Fix Gate VPS — 2026-12-04 WIB

- **Perbaikan gate deploy VPS (`native/plugins/john/wa_hooks.py`, `native/scripts/mention_patterns.py`):**
  - `wa_hooks.py` memakai `snapshot_registration` alih-alih `platform_registry.get('whatsapp')` agar registrasi plugin `john` tidak memicu pemuatan plugin `whatsapp` secara rekursif/timeout 10 detik saat `PluginManager.discover_and_load()`.
  - `mention_patterns.py` menulis `whatsapp.mention_patterns` memakai `hermes_yaml.roundtrip_yaml()` dalam block style + `DoubleQuotedScalarString` agar pola regex `"(?i)\\bjohn\\b"` tidak rusak saat ditulis setelah flow mapping.
- **Implementasi Fase 2 (`native/plugins/john/personal_wa_triage.py`, `personal_wa.py`, `schemas.py`, `tools.py`, `heartbeat.py`, `briefing.py`, `native/host/HEARTBEAT.md`, `knowledge/tools/inventory.md`, `native/personal_wa/listener.mjs`):**
  - Ekstraktor loopback nol-tool (`cx/gpt-6-luna`, JSON terstruktur) + **Policy Gate deterministik** di Python: allowlist aksi (`create_todo`/`update_todo`/`create_reminder`/`update_reminder`/`create_commitment`), `fromMe == True` untuk komitmen, verifikasi tumpang tindih leksikal target pada pesan asli sebelum auto-update/soft-delete (target ambigu otomatis turun ke antrean konfirmasi `personal_wa_pending`), penjagaan prompt-injection & ID pesan palsu, dedup 7 hari, serta circuit breaker (`5`/chat/3 jam, `15`/hari global).
  - Audit & 1-pesan undo (`personal_wa_actions` menyimpan `before_json`/`after_json`, termasuk `restore_task` untuk pembatalan todo + kalibrasi otomatis lantai keyakinan `+0.05` hingga `0.95` setelah `>=3` undo).
  - Fast-path kata kunci mendesak (debounce 120 detik), triase hening selama jam senyap `heartbeat.py`, sensor `personal_wa_pending`/`personal_wa_audit`, serta footer khusus DM owner di `briefing.py`. Tidak ada file beku yang disentuh.
- **Verifikasi lokal:** `node --check`, `py_compile`, 64 tes Python (`test_personal_wa`, `test_heartbeat`, `test_frozen_files`, `test_plugin_manifests`, `test_evolution`, `test_mention_patterns`, `test_mentions`, `test_group_context`) lulus (61 pass, 3 skipped butuh `HERMES_SOURCE`), dan `npm test` exit 0 (323 Node pass, 1 skipped, self-test modul, `runner`, 11 bridge unittest).

## Personal WA (#1) Read-Only Sidecar & Whitelist (Fase 1) — 2026-12-04 WIB

- **Spesifikasi lengkap (`docs/plans/personal-wa-source-of-truth-spec.md`):** arsitektur 3 fase agar John (WA #2) dapat membaca chat/grup WA pribadi (#1) yang di-whitelist secara aman (read-only sidecar, pemisahan DB `personal_wa.db` vs `bot.db`, triage + Policy Gate deterministik, Silent Auto-Write untuk keyakinan tinggi + Confirm queue untuk yang ragu, audit `before_json`/`after_json` + undo, OCR selektif, serta integrasi Living Agent ke `heartbeat.py`, `briefing.py`, `reflection.py`, `knowledge.py`, dan `evolution.py`).
- **Implementasi Fase 1 (`native/personal_wa/listener.mjs`, `native/host/john-personal-wa.service`, `native/scripts/pair_personal_wa.py`, `native/plugins/john/personal_wa.py`, `schemas.py`, `tools.py`, `plugin.yaml`, `heartbeat.py`, `native/host/HEARTBEAT.md`, `knowledge/tools/inventory.md`, `native/scripts/deploy_host.py`):**
  - Sidecar Node.js (`listener.mjs`, nol dependensi npm baru, Node 22+ `node:sqlite`) berjalan terpisah di unit `john-personal-wa.service` tanpa primitif kirim (`sendMessage`/`relayMessage`/`readMessages`), `markOnlineOnConnect: false`, `syncFullHistory: false`, dan HTTP API loopback-only (`127.0.0.1:3015`) GET-only (`/health`, `/chats`) dengan bearer token `0o600`.
  - Drop pesan non-whitelist langsung di RAM sebelum menyentuh disk/SQLite; hanya metadata direktori (`chat_directory`) yang diindeks; mendukung ekspansi alias LID dua arah yang terverifikasi.
  - Tool khusus DM owner `john_personal_wa` (`status`, `list_chats`, `whitelist_add`, `whitelist_remove`) dan sensor pasif `personal_wa_health` di `heartbeat.py` (senyap saat belum di-pair, waspada saat sesi terputus/logged out), serta helper pairing SSH `pair_personal_wa.py` dan integrasi deploy/rollback di `deploy_host.py`. Tidak ada file beku yang disentuh.
- **Verifikasi lokal:** `node --check native/personal_wa/listener.mjs`, `py_compile`, `npm test` exit 0 (323 Node pass termasuk 6 tes `tests/personal_wa_listener.test.js`, 1 skipped, semua self-test modul, `runner`, dan 11 bridge unittest), serta 37/37 unit test Python (`test_personal_wa`, `test_heartbeat`, `test_frozen_files`, `test_plugin_manifests`, `test_evolution`) lulus.

## Perbaikan Hook Live `WhatsAppAdapter` (`[NO_REPLY]`, Pengamatan Pasif Grup) & Pemicu `"john"` — 2026-12-03 WIB

- **Akar masalah `[NO_REPLY]` bocor & konteks pasif grup kosong:** Hermes memuat plugin platform WhatsApp dengan namespace dinamis `hermes_plugins.whatsapp_platform.adapter` (`_NS_PARENT = "hermes_plugins"`) dan mendaftarkannya ke `gateway.platform_registry.platform_registry`. Karena `mentions.py` (`install_outbound_mentions`) dan `group_context.py` (`install_group_observer`) sebelumnya mengimpor `plugins.platforms.whatsapp.adapter`, kedua patch menempel pada salinan kelas `WhatsAppAdapter` kedua yang tidak dipakai gateway live.
- **Perbaikan (`native/plugins/john/wa_hooks.py`, `mentions.py`, `group_context.py`, `native/scripts/bridge_resilience.py`, `native/plugins/john/persona.py`, `inbound.py`, `native/scripts/mention_patterns.py`):**
  - `wa_hooks.py` menyediakan `register_whatsapp_adapter_patch()` yang memindai `sys.modules` (`hermes_plugins.*` maupun `plugins.platforms.whatsapp.adapter`) dan membungkus `platform_registry.get/register/create_adapter` agar `mentions.py` dan `group_context.py` selalu menempel ke `WhatsAppAdapter` live (termasuk `standalone_sender_fn`).
  - `bridge_resilience.py` menambah guard defense-in-depth di `bridge.js POST /send` (baik fresh maupun upgrade dari patch sebelumnya) untuk menekan pesan literal `[NO_REPLY]`/`NO_REPLY` (`200 { success: true, messageId: 'suppressed', suppressed: true }`).
  - `persona.py`, `inbound.py`, dan `mention_patterns.py` menyederhanakan pemicu grup menjadi `NAME_MENTION_PATTERN = r'(?i)\bjohn\b'` (`is_name_mention` + `addressed_group`) sebagai alternatif langsung `@mention`/reply tanpa pengklasifikasi LLM atau varian `jon`/`jhon`/`mustard`.
- **Verifikasi lokal:** `py_compile`, 87 unit test Python (`test_bridge_resilience`, `test_mentions`, `test_persona_context`, `test_group_context`, `test_mention_patterns`, `test_frozen_files`, `test_reflection`, `test_knowledge`, `test_hour_context`) lulus (81 pass, 6 skipped butuh `HERMES_SOURCE`), dan `npm test` exit 0 (317 Node pass, 1 skipped, runner + 11 bridge).

## Perbaikan Bug Mention Baileys `7.0.0-rc13` & Sinkronisasi Nama Kontak WA — 2026-12-03 WIB

- **Akar masalah tag WhatsApp masih tampil putih (`@94721745653901`, `@262783346155697`):** inspeksi langsung `WhiskeySockets/Baileys` pada pin upstream `4e724cc` (`@whiskeysockets/baileys@7.0.0-rc13`) membuktikan `generateWAMessageContent` memeriksa `if (key && 'contextInfo' in key)` tanpa cabang `else` (baru diperbaiki di Baileys commit `802d5f6`). Karena `extContent = { text }` tidak punya properti `contextInfo`, `payload.mentions` diabaikan total oleh Baileys!
- **Perbaikan mention & kontak (`native/scripts/bridge_resilience.py`, `native/plugins/john/mentions.py`, `persona.py`, `native/tests/test_bridge_resilience.py`, `test_mentions.py`, `test_persona_context.py`):**
  - `bridge_resilience.py` (idempoten baik pada `4e724cc` maupun upgrade dari `6287236`) menyetel `payload.contextInfo = { ...(payload.contextInfo || {}), mentionedJid: ... }` di `POST /send` dan `POST /send-media`, menyelaraskan media caption via `alignGroupMentions`, serta menyinkronkan nama kontak/pushName (`messaging-history.set`, `contacts.upsert`, `contacts.update`, `messages.upsert`, `groupMetadata`) ke `john-contacts-cache.json`.
  - `mentions.py` & `persona.py` membaca `john-contacts-cache.json` (`load_bridge_contact_names`, `lookup_bridge_contact_name`) sebagai fallback `mentioned_people`, `speaker_display_name`, `quoted_author.display_name`, dan resolusi `@Nama` grup untuk anggota yang belum tersimpan di SQLite `contacts`.
- **Verifikasi lokal:** `py_compile`, uji patch terhadap `bridge.js@4e724cc` + `node --check`, 49 unit test Python (`test_bridge_resilience` termasuk uji Node `recordContactNames`/`alignGroupMentions`, `test_mentions`, `test_persona_context`, `test_group_context`, `test_frozen_files`) lulus (47 pass, 2 skipped butuh `HERMES_SOURCE`), dan `npm test` exit 0.

## Gate Hibrida 2-Tahap Panggilan Grup & Perbaikan Mention Grup WA — 2026-12-03 WIB

- **Gate hibrida 2-tahap (`native/plugins/john/persona.py`, `inbound.py`, `group_context.py`, `native/scripts/mention_patterns.py`):**
  - `whatsapp.mention_patterns` memakai pra-filter longgar `CANDIDATE_CALL_PATTERN` (`john`/`jon`/`jhon`/`jogn`/`johm`/`mustard`), sementara `classify_group_addressing()` di `pre_gateway_dispatch` membagi 3 jalur: `@mention`/reply & vokatif langsung (`"Oi John"`, `"Oi oi john"`, `"john?"`) = 0 LLM; non-kandidat = 0 LLM; kandidat ambigu (`"Ngetes doang jogn"`, `"brrti jon bisa baca chat kita dong"`) = triase `YES`/`NO` loopback cepat (`cx/gpt-6-luna`, timeout 5s, fail-closed `NO`). Pesan yang ditolak Tahap 2 tetap masuk ke buffer pasif dan `chat_daily_log` via `observe_skipped_group_event`.
- **Perbaikan tag anggota grup (`native/plugins/john/mentions.py`, `persona.py`, `inbound.py`, `group_context.py`, `native/scripts/bridge_resilience.py`):**
  - Akar masalah `@262783346155697` tampil putih tanpa biru/notifikasi: LID 15 digit yang belum ada di cache partisipan/mapping terjebak cabang fallback `9 <= len(phone) <= 15` menjadi `262783346155697@s.whatsapp.net`, dan anggota grup di luar `contacts` belum punya nama di `mentioned_people`.
  - Perbaikan: cache nama tampilan anggota grup (`remember_chat_member_name` / `lookup_chat_member_name` / `chat_member_name_aliases`), deteksi LID mentah 14–20 digit non-`62`/`0` ke `@lid`, serta patch idempoten `alignGroupMentions` pada `bridge.js POST /send` untuk menyelaraskan `@<id>` dan `mentions` terhadap `sock.groupMetadata(chatId)` (`p.id`, `p.lid`, `p.phoneNumber`).
- **Verifikasi lokal:** `py_compile` lulus, 83 unit test Python (`test_persona_context`, `test_mention_patterns`, `test_mentions`, `test_group_context`, `test_bridge_resilience` termasuk `node --check` + uji `alignGroupMentions` di Node, `test_frozen_files`, `test_reflection`, `test_knowledge`, `test_hour_context`) lulus (77 pass, 6 skipped butuh `HERMES_SOURCE`), dan `npm test` exit 0.

## Pemicu Panggilan Nama Grup, Reset Konteks 00:00 WIB & Ringkasan Harian Per Chat — 2026-12-03 WIB

- **Pemicu vokatif di grup (`native/plugins/john/persona.py`, `native/scripts/mention_patterns.py`, `deploy_host.py`, `provision_host.py`, `native/tests/test_persona_context.py`, `test_mention_patterns.py`):** menambah `VOCATIVE_MENTION_PATTERNS` + `is_vocative_call` pada `addressed_group()` dan sinkron ke `whatsapp.mention_patterns` saat deploy/provision (dengan rollback byte-persis `config.yaml`). Panggilan langsung (`"oi john ..."`, `"john, ..."`, `"john?"`, `"..., john"`, `"John"`) kini memicu balasan, sedangkan sebutan orang ketiga (`"John lucu ya"`, `"tadi si john error"`) tetap hanya masuk pengamatan pasif.
- **Reset konteks harian 00:00 WIB + grace 30 menit (`native/plugins/john_hour/policy.py`, `native/plugins/john_hour/__init__.py`, `native/scripts/session_policy.py`, `native/plugins/john/group_context.py`, `native/tests/test_hour_context.py`, `test_group_context.py`):** mengganti batas 60 menit dengan `min(start_of_today_wib, now - 1800)`, batas `MAX_DAILY_TURNS = 40` pada `john_hour`, rollover `john_daily_reset` lintas tanggal WIB (>=30 menit jeda), serta buffer grup pasif `40` item / `4.800` karakter (`15.000` byte `bot_settings`).
- **Ringkasan harian pengetahuan per chat & grup (`native/plugins/john/store.py`, `group_context.py`, `inbound.py`, `reflection.py`, `knowledge.py`, `persona.py`, `schemas.py`, `deploy_host.py`, `knowledge/chats/.gitkeep`, `native/tests/test_knowledge.py`, `test_reflection.py`):** menambah tabel defensif `chat_daily_log` (retensi 2 hari) yang merekam pesan grup pasif maupun pesan masuk DM/grup yang diproses. `reflection.py` (default `23:50 WIB`) merangkum tiap chat/grup aktif non-owner-DM (`>= 3` pesan, max `15` chat/malam) ke `knowledge/chats/<safe_chat_key>/YYYY-MM-DD.md` (retensi 14 hari), dan `knowledge.py` menyuntikkan maksimal 2 hari ringkasan terbaru (`MAX_EPISODE_CHARS=1200`) secara terisolasi per `chat_id`.
- **Verifikasi lokal:** `py_compile` semua file Python yang diubah/ditambah lulus; 89 unit test Python (`test_persona_context`, `test_mention_patterns`, `test_hour_context`, `test_group_context`, `test_knowledge`, `test_reflection`, `test_frozen_files`, `test_evolution`, `test_heartbeat`, `test_store_compatibility`) lulus (84 pass, 5 skipped karena butuh `HERMES_SOURCE` di gate VPS); `npm test` exit 0 (317 Node pass, 1 skipped, module self-tests, `scripts/test_runner.py`, 11 unittest `hermes_bridge`). Tidak ada file beku yang disentuh.

## Pemulihan Audio Video Native via `ag/gemini-4-hydrogen-medium` — 2026-12-01 WIB

- **Akar masalah John tidak bisa mendengar audio/backsound video:** `auxiliary.video.model` masih tertahan di `cx/gpt-6-luna` (tidak menerima MP4 mentah), sehingga `attachments.py` jatuh ke jalur storyboard JPEG tanpa audio (dan Whisper hanya mentranskrip ucapan, bukan musik/backsound).
- **Probe live VPS:** mengirim `vid_ff729d8e44bd.mp4` langsung ke `ag/gemini-4-hydrogen-medium` via 9Router berhasil (HTTP 200) mengidentifikasi genre musik, instrumen, vokal, dan lirik secara akurat.
- **Perbaikan (`native/scripts/media_models.py`, `native/plugins/john/attachments.py`, `native/tests/test_media_models.py`, `AGENTS.md`, `FEATURES.md`):** menyetel `auxiliary.video.model` ke `ag/gemini-4-hydrogen-medium` (tetap menjaga `auxiliary.vision` & `auxiliary.approval` di `cx/gpt-6-luna` serta mempertahankan fallback storyboard JPEG otomatis jika `ag/` gangguan), memperbarui prompt analisis video agar eksplisit mencakup audio/backsound/musik.

## Perbaikan Bridge WA 405 (Offline) & Retry Unduh Stiker/Media — 2026-12-01 WIB

- **Akar masalah offline sejak 07:21 WIB:** `bridge.log` menunjukkan loop `Connection closed (reason: 405)` karena `bridge.js` memakai `fetchLatestBaileysVersion()` (`2.3000.1043857760`, sudah ditolak WhatsApp) alih-alih versi live `fetchLatestWaWebVersion()` (`2.3000.1056616254`).
- **Akar masalah stiker gagal (`[sticker could not be downloaded]`):** `bridge.log` mencatat `[bridge] failed to download inbound sticker: fetch failed` pada `downloadMediaMessage` sekali jalan tanpa retry.
- **Perbaikan (`native/scripts/bridge_resilience.py`, `native/scripts/deploy_host.py`, `native/tests/test_bridge_resilience.py`):** menambah helper deploy idempoten (dengan rollback byte-persis) yang memprioritaskan `fetchLatestWaWebVersion()` (fallback `fetchLatestBaileysVersion()`) dan membungkus `downloadMediaMessage` dengan 3 percobaan (backoff 400ms/1000ms).
- **Verifikasi:** patch diterapkan langsung di VPS + restart `john-native` -> `/health` kembali `status: connected`; `py_compile`, `test_bridge_resilience.py` (2/2 OK termasuk `node --check`), dan `npm test` exit 0 (317 pass, 1 skipped, runner + 11 bridge).

## Pemulihan Format Pengingat Deadline & Guardrail Anti-Regresi — 2026-12-01 WIB

- **Format pengingat deadline tugas (`native/plugins/john/jobs.py`, `native/tests/test_jobs.py`, `FEATURES.md`):** memulihkan `emit_record` dari regresi commit `bf179b0` kembali ke format terkunci `dbf69fb`/`c4beee6` (`_[H-1 DEADLINE]_` / `_[⚠️DEADLINE⚠️]_`, `*<judul>*`, `🔴 *TERLEWAT*` saat jatuh tempo, `Senin, DD-MM-YYYY • HH.MM WIB`, tanpa header legacy `⏰ [Pengingat Deadline Tugas]`, tanpa `#tugas`, tanpa `#done <id>`). `jobs.py` dan `agenda.py` tetap di `FROZEN_PATTERNS`.
- **Guardrail anti-regresi (`AGENTS.md`):** menambahkan aturan wajib `git log -n 5 -p <file>` sebelum mengubah perilaku/format, pemisahan tegas `native/` vs legacy `src/`, larangan menulis ulang assertion tes eksisting tanpa izin eksplisit, dan daftar ringkas `Locked Decisions` yang selalu dimuat di setiap sesi.
- **Verifikasi lokal:** `py_compile` (`jobs.py`, `test_jobs.py`), `test_frozen_files` (12/12 OK), `test_jobs` (12/12 non-upstream OK; 2 tes upstream butuh `HERMES_SOURCE` di gate VPS), dan `npm test` exit 0 (317 pass, 1 skipped, module self-tests, `scripts/test_runner.py`, 11 unittest `hermes_bridge`).

## Pembaruan Persona Joker Satiris Gen Z & Natural WA — 2026-11-30 WIB

- **Kepribadian & nada (`native/host/PERSONALITY.md`, `native/host/SOUL.md`, `native/plugins/john/persona.py`):**
  - Memperbarui gaya bicara untuk DM Rafid, Karimah, Razita, dan grup teman agar terasa seperti ngobrol dengan manusia beneran di WhatsApp: joker, satiris, boleh roasting ringan situasi maupun lawan bicara, punya opini sendiri (melarang sikap netral kaku ala bot), tekstur WA natural (`ga`, `yg`, `bgt`, `brp`, `jir`, `lah`, `sih`; huruf kapital awal normal), dan brainrot/meme Gen Z tipis (`cooked`, `locked in`, `aura minus`, `delulu`, `npc`, `🥀`, `💀`, `😭`) hanya pas cocok (maksimal satu per kalimat).
  - Menjaga dinding sopan khusus DM Mami/Papi dan grup keluarga (`aku/kamu`, hangat, manusiawi, tanpa `gw/lu` maupun brainrot) serta mode empati/jelas untuk kabar duka, curhat serius, pengingat, dan konfirmasi tugas.
- **Verifikasi lokal:** `py_compile native/plugins/john/persona.py` lulus, `test_persona_context.py` + `test_frozen_files.py` (24/24 OK), dan `npm test` exit 0 (317 pass, 1 skipped, module self-tests, `scripts/test_runner.py`, 11 unittest `hermes_bridge`). Belum di-commit/push/deploy ke VPS.

## Penggantian Model Default ke `ag/gemini-4-hydrogen-medium` & Klarifikasi `john_runtime` — 2026-11-30 WIB

- **Diagnosis "commit lama `afbc8c19`" & status CI/VPS:** pengecekan langsung ke VPS mengonfirmasi `Deploy John Native` sudah mengaktifkan rilis `bf179b0` (`/home/ubuntu/.local/share/john-native/code -> .../releases/bf179b0ad722067a60f873650a7068bf50eb5c9c`, `active-release.json` mutakhir, `john-native.service` aktif). John keliru membaca checkout workspace lama di `business_checkout_head` (`afbc8c19`) alih-alih `source_revision` dari `john_runtime(action='inspect')`.
- **Model default (`native/scripts/default_model.py`, `native/scripts/deploy_host.py`, `native/tests/test_default_model.py`):** menambahkan helper deploy `default_model.apply` (dengan rollback byte-persis `config.yaml`) yang menyetel `model.default` ke `ag/gemini-4-hydrogen-medium` pada profil `default` dan `owner` setiap deploy tanpa menyentuh `auxiliary.vision`/`video`/`approval` (`cx/gpt-6-luna` dipertahankan karena probe `ag/gemini-4-hydrogen-medium` pada `max_tokens` rendah menghabiskan budget untuk reasoning).
- **Skema `john_runtime` (`native/plugins/john/schemas.py`):** memperjelas agar pertanyaan commit/versi aktif selalu memanggil `john_runtime(action='inspect')` dan melaporkan `source_revision`.
- **Verifikasi lokal:** `py_compile` (`default_model.py`, `deploy_host.py`, `schemas.py`) lulus, `test_default_model.py` (3/3 OK), `test_media_models.py` (3/3 OK), `test_frozen_files.py` (12/12 OK), dan `npm test` exit 0 (317 pass, 1 skipped, module self-test, `scripts/test_runner.py`, 11 unittest `hermes_bridge`).

## Perbaikan Persona Grup Teman, Anti-Dobel Tag & Format Pengingat Lama — 2026-11-30 WIB

- **Persona grup teman vs keluarga (`native/plugins/john/persona.py`, `native/host/PERSONALITY.md`, `native/host/SOUL.md`, `native/tests/test_persona_context.py`):**
  - Menambah `_is_family_group(chat_name, speaker_name)` pada `persona.py`: grup keluarga (`hs2r`, `keluarga`, `family`, `mami`, `papi`, `rumah`, `ortu`, dll.), pembicara Mami/Papi, dan grup tanpa nama tetap memakai `aku/kamu, santun dan hangat, singkat; tanpa gw/lu`. Grup teman/kampus bernama (misal `InformatIEEEon`) kini mendapat nada Gen Z akrab (`gw/lu`, `wkwk`, `sat-set`, tidak kaku).
  - Memperbarui `PERSONALITY.md` & `SOUL.md` untuk membedakan grup keluarga vs grup teman serta melarang GPT-ism (`"You're right"`, `"Good catch"`, `"My bad"`, spam `😅`, dan maaf kaku ala CS).
- **Anti-pesan ganda `john_tag_members` (`native/plugins/john/mentions.py`, `tools.py`, `schemas.py`, `test_tag_members.py`, `test_mentions.py`):**
  - `dispatch_tag_members` memanggil `record_direct_tag_send(chat_id)` setelah `POST /send` berhasil dan mengembalikan `already_delivered: True` + `instruction` agar model membalas `[NO_REPLY]`.
  - `install_outbound_mentions()` di `mentions.py` menekan pengiriman literal `[NO_REPLY]` dan menerapkan peredaman one-shot `consume_direct_tag_suppression(chat_id)` (TTL 20 detik) pada `WhatsAppAdapter._post_bridge_message` (`path == 'send'`) sehingga balasan LLM kedua tidak pernah terkirim ke WhatsApp, mengembalikan hasil kompatibel `SendResult` (`success=True, message_id='suppressed'`).
- **Format pengingat deadline tugas lama & pembekuan (`native/plugins/john/jobs.py`, `frozen.py`, `test_jobs.py`, `test_frozen_files.py`):**
  - Memulihkan `emit_record` untuk deadline todo H-1 dan lewat deadline ke format klasik `src/scheduler.js`: `⏰ [Pengingat Deadline Tugas]` (`_Tenggat waktu 1 jam lagi!_` / `_Tenggat waktu sudah tiba!_`, `🟡 *[SEGERA] ...*` / `🔴 *[TERLEWAT] ...*`, tag `` `#tugas` `` / `[Terlewat]`, `_Tandai selesai: ketik #done <id>_`).
  - Menambahkan `native/plugins/john/jobs.py` dan `native/plugins/john/agenda.py` ke `FROZEN_PATTERNS` di `frozen.py`.
- **Verifikasi lokal:** `py_compile` semua file Python yang diubah lulus, `test_persona_context.py` (12/12 OK), `test_mentions.py` (9 OK, 1 skipped butuh `HERMES_SOURCE`), `test_frozen_files.py` (12/12 OK), `test_evolution.py` (5/5 OK), `test_jobs.py` (12/14 non-upstream OK; 2 tes butuh `HERMES_SOURCE`), serta `npm test` exit 0 (317 Node pass, 1 skipped, module self-test, `scripts/test_runner.py`, 11 unittest `hermes_bridge`).
- **Belum terverifikasi lokal:** `test_tag_members.py` dan 2 tes upstream di `test_jobs.py` (membutuhkan `HERMES_SOURCE`, akan terverifikasi penuh oleh gate VPS saat push `main`) serta pengujian chat WhatsApp live sesudah deploy.

## Evolusi JARVIS, Sensor Ambien & Perbaikan Guardian Approval — 2026-11-30 WIB

- **Perbaikan `auxiliary.approval.model` (`native/scripts/owner_approvals.py`, `native/tests/test_owner_approvals.py`):** diganti dari `ag/gemini-3.8-flash-low` (502 mati) ke `cx/gpt-6-luna` (terverifikasi live di 9Router VPS dalam 6.69s mengembalikan `'APPROVE'`).
- **Modul evolusi JARVIS (`native/plugins/john/evolution.py`, `john_evolve`, `knowledge/proposals/.gitkeep`, `knowledge/skill_drafts/.gitkeep`):**
  - Proposal perubahan file inti beku (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `quick_lists.py`) disimpan di `knowledge/proposals/` dengan status `pending`/`applied_by_owner`/`dismissed`; file beku sendiri tidak disentuh.
  - Draft skill otonom disimpan di `knowledge/skill_drafts/<slug>/SKILL.md` dan dipromosikan ke skill owner hanya lewat `promote_draft`.
  - Pelacak komitmen (`knowledge/commitments.json`) menangkap janji owner DM lewat `learning.py` (`allow_commitments` hanya aktif untuk DM owner di `inbound.py`), diingatkan oleh heartbeat setelah 18 jam.
  - Review mingguan (`knowledge/episodes/weekly-YYYY-Www.md`) berjalan otomatis di refleksi Minggu atau via `john_evolve weekly_review`.
- **Sensor ambien & konteks (`heartbeat.py`, `HEARTBEAT.md`, `reflection.py`, `knowledge.py`, `persona.py`, `deploy_host.py`):** heartbeat memantau `infra_health` (`/v1/models`, disk >=85%, bridge `/health`), `deploy_failed`, `commitment_due`, dan `evolution_ready`; refleksi malam dapat mengeluarkan `skill_draft` dan `core_proposal` beku; DM owner memuat ringkasan `[EVOLUSI & KOMITMEN]` secara terisolasi.
- **Verifikasi lokal:** `py_compile` semua file Python yang diubah lulus, 75 unit test Python (`test_evolution.py`, `test_heartbeat.py`, `test_reflection.py`, `test_knowledge.py`, `test_learning.py`, `test_frozen_files.py`, `test_media_models.py`, `test_group_context.py`, `test_persona_context.py`) lulus (1 skipped butuh `HERMES_SOURCE`).
- **Belum terverifikasi lokal:** tes `test_owner_approvals.py` dan suite `native/scripts/test_runtime.py` penuh (memerlukan `HERMES_SOURCE`, akan terverifikasi oleh gate VPS saat push `main`) serta aktivasi live DM owner.

## Perbaikan Vision Gambar, Stiker Animasi, Video & GIF WhatsApp — 2026-11-30 WIB

- **Akar masalah gambar gagal pada 19:14 WIB (`HTTP 502`):** Log live `journalctl --user -u john-native` menunjukkan `vision_tools.py` gagal dua kali karena `auxiliary.vision.model` dan `auxiliary.video.model` di kedua profil VPS masih tertinggal di `ag/gemini-3.8-flash` (provider Antigravity tanpa koneksi aktif), sementara `model.default` sudah `cx/gpt-6-luna`. Probe 9Router mengonfirmasi `cx/gpt-6-luna` mendukung JPG, WebP statis/animasi (frame 1), dan storyboard JPEG multi-frame (serta `qd/gmodel`/`qd/qmodel_latest` untuk JPG), sedangkan MP4 mentah gagal pada `cx/gpt-6-luna`.
- **Perbaikan yang diterapkan:**
  - `native/scripts/media_models.py`, `deploy_host.py`, `provision_host.py`, dan `native/plugins/john/heartbeat.py`: menyinkronkan `auxiliary.vision` & `auxiliary.video` saat deploy/provision (dengan rollback byte-persis `config.yaml`) ke model vision aktif (`cx/gpt-6-luna` / `model.default` aktif) serta mengganti default `heartbeat.py` dari `ag/gemini-3.8-flash-low` ke `cx/gpt-6-luna`. (`native/scripts/owner_approvals.py` tidak diubah).
  - `native/plugins/john/attachments.py` & `__init__.py`: menambah `install_vision_resilience()` (retry sekali ke model utama/`qd/gmodel` pada error `502`/provider mati), memperluas `record_video` untuk kutipan video, `.gif`, dan pesan multi-lampiran, serta menambah jalur storyboard JPEG (`ffmpeg`/`PIL`) + transkrip opsional (`JohnWhisper`) untuk `analyze_video` pada model non-`ag/`.
  - `native/plugins/john/inbound.py` & `group_context.py`: memperluas `route_sticker_to_vision` untuk stiker animasi `.webp` (merender grid 2x2 `_frames.jpg` di cache yang sama) dan kutipan stiker, menyuntikkan petunjuk `john_attached_video` saat lampiran video terdeteksi, serta menangkap video grup pasif (`latest_observed_group_video`).
  - `native/plugins/john/attachments.py`: memulihkan delegasi `vision._handle_video_analyze` ketika `auxiliary.vision.provider != 'custom'` agar kompatibilitas upstream/tes grup tetap utuh sebelum fallback storyboard.
- **Verifikasi lokal:** `py_compile` semua file diubah lulus, seluruh unit test standalone media/group/living-agent/frozen-files serta 6 tes standalone `test_scoped_video.py` lulus, dan `npm test` exit 0.

## Smart Heartbeat & Nightly Reflection (Living Agent Slice 1 & 2) — 2026-11-30 WIB

- Mengimplementasikan dua tahap Living Agent khusus DM owner dengan prinsip nol dependensi npm baru, file beku tidak disentuh, dan nol token saat idle:
  - **Slice 1 (`native/host/HEARTBEAT.md`, `native/plugins/john/heartbeat.py`):** tool `john_heartbeat` (`status`, `configure`, `pause`, `check_now`), jadwal default `0 8,11,14,17,20 * * *` WIB dengan jam senyap `21:00-08:00 WIB`, 4 sensor deterministik read-only (todo overdue/<=24j, acara 3-6j, logbook dirty/error + `john_workflow` stalled/blocked, kebersihan Layer 3), cooldown per fingerprint di `bot_settings`, triase Flash Low loopback (`HEARTBEAT_OK` vs 1 bubble WA), dan claim-before-send via `shared_delivery.py`.
  - **Slice 2 (`native/plugins/john/reflection.py`, `knowledge/episodes/.gitkeep`, `native/plugins/john/knowledge.py`, `persona.py`):** tool `john_reflection` (`status`, `configure`, `pause`, `run_now`), jadwal default `23:30 WIB` senyap tanpa WA malam, pembersihan deterministik + baca `profiles/owner/state.db` (`source='whatsapp'`) hari ini -> tulis `knowledge/episodes/YYYY-MM-DD.md` (retensi 14 hari) & ringkas file `learned/`/`preferences/` >25 bullet dengan penjagaan `frozen.py`. `knowledge.py` memuat 2 episode terbaru khusus DM owner (`include_episodes=bool(owner and not group)`) dan mendukung pencarian kata kunci pada isi file.
  - **Wiring & deploy:** `schemas.py`, `tools.py`, `cron_notices.py`, `knowledge/tools/inventory.md`, `native/scripts/provision_host.py`, dan `native/scripts/deploy_host.py` (salin `HEARTBEAT.md` ke profil owner dengan rollback byte-persis dan buat `knowledge/episodes/`). Aktivasi cron bersifat opt-in aman dari DM owner (`john_heartbeat configure` / `john_reflection configure`) setelah deploy.
- Verifikasi lokal: `py_compile` semua file Python yang diubah lulus, 58/58 unit test Python (`test_heartbeat.py`, `test_reflection.py`, `test_knowledge.py`, `test_frozen_files.py`, `test_learning.py`, `test_persona_context.py`) lulus, dan `npm test` exit 0 (317 Node pass, 1 skipped, module self-test, runner, 11 unittest bridge).
- Belum terverifikasi lokal: suite `native/scripts/test_runtime.py` penuh di VPS (`HERMES_SOURCE`) serta aktivasi live `john_heartbeat configure` / `john_reflection configure` lewat DM owner WhatsApp setelah deploy.

## Perbaikan tag / mention WhatsApp asli — 2026-11-30 WIB

- Akar masalah: `WhatsAppAdapter.send` / `_send_media_to_bridge` di upstream
  `hermes-source` tidak mengisi `mentions` saat memanggil `bridge.js /send`,
  `speaker_prompt` belum memetakan `mentionedIds` ke nama kontak, dan
  `john_tag_members` gagal mencocokkan nama anggota ketika `bridge.js /chat/:id`
  hanya mengembalikan `participants` berupa `<lid>@lid`.
- `native/plugins/john/mentions.py` (didaftarkan di `__init__.py`): membungkus
  `WhatsAppAdapter._post_bridge_message` (`/send`, `/send-media`) dan
  `_standalone_send` secara idempoten untuk menyelesaikan `@Nama`/`@telepon`/
  `@LID` ke token JID grup (`@<lid>`) atau DM (`@<phone>`) serta mengisi
  `payload['mentions']` (melindungi blok kode, URL, email, dan menjaga privasi
  peserta grup otoritatif).
- `native/plugins/john/persona.py`: menambah `mentioned_people` pada
  `speaker_prompt` grup untuk `mentionedIds` non-bot.
- `native/plugins/john/inbound.py` & `group_context.py`: mencatat JID peserta
  chat ke cache in-memory `remember_chat_participants`.
- `native/plugins/john/tools.py`: `dispatch_tag_members` (`john_tag_members`)
  kini memperkaya `members` dan mencocokkan target nama/telepon terhadap
  `participants` `<lid>@lid` via `contacts` dan pemetaan LID.
- Verifikasi lokal: `test_mentions.py` (8 lulus, 1 skipped karena butuh
  `HERMES_SOURCE`), `test_persona_context.py` (11/11 lulus),
  `test_group_context.py` (3 lulus, 1 skipped), `test_frozen_files.py`
  (11/11 lulus), dan `npm test` exit 0 (317 Node pass, 1 skipped, runner + 11 bridge).
- Belum terverifikasi lokal: integrasi `WhatsAppAdapter` live (`HERMES_SOURCE`)
  dan chat WhatsApp grup nyata setelah deploy VPS.

## Lingkaran putih untuk todo tanpa deadline — 2026-11-30 WIB

- `native/plugins/john/quick_lists.py` (`color_for`) dan `src/db.js`
  (`colorForDays`) sekarang mengembalikan `⚪` untuk item tanpa deadline
  (`days is None` / `null`/`undefined`) menggantikan `🟠`.
- `native/plugins/john/briefing.py` (`_card_boundary_truncate`) kini mengenali
  `⚪` di `_CARD_START` (tetap menerima `🔴🟡🟢🟠⚪`) agar pemotongan pesan
  briefing harian tidak memotong kartu todo tanpa deadline di tengah kartu.
- `FEATURES.md` dan tes (`tests/db.test.js`, `native/tests/test_quick_lists.py`,
  `native/tests/test_briefing.py`) diperbarui untuk `⚪`.
- Verifikasi lokal: `npm test` exit 0 (317 pass, 1 skipped, module self-test,
  `scripts/test_runner.py`, 11 unittest `hermes_bridge`), `CardTruncationTests`
  di `native/tests/test_briefing.py` (6/6 OK), dan verifikasi langsung
  `quick_lists.color_for`/`card`/`list_display`.
- Belum terverifikasi lokal: suite `native/tests/test_quick_lists.py` dan
  `BriefingTestBase` penuh (memerlukan `HERMES_SOURCE`, akan terverifikasi saat
  deploy native di VPS) serta tampilan chat WhatsApp live.

## Konteks grup WhatsApp bersama & buffer pasif — 2026-11-28 WIB

- Diagnosis chat grup `HS2R`: `gateway.group_sessions_per_user` pada Hermes
  tersemat default ke `True` (`gateway/config.py`) dan belum ditimpa, sehingga
  Rafid dan Mami terisolasi di sesi grup berbeda. Selain itu,
  `whatsapp.require_mention=True` menggugurkan pesan grup tanpa tag sebelum
  disimpan ke SessionDB (berbeda dari Telegram yang punya buffer `observed`).
- `native/scripts/provision_host.py`, `native/scripts/group_sessions.py`, dan
  `native/scripts/deploy_host.py`: menerapkan `gateway.group_sessions_per_user=false`
  pada home profil dengan rollback byte-persis saat deploy.
- `native/plugins/john/group_context.py`, `inbound.py`, dan `__init__.py`:
  membungkus `WhatsAppAdapter._build_message_event` secara idempoten agar pesan
  grup diizinkan yang tidak men-tag bot tetap dicatat dalam buffer bergulir
  60 menit per grup (termasuk kutipan & path foto cache tervalidasi) tanpa
  memicu balasan, lalu disuntikkan via `channel_prompt` saat John ditandai.
- `native/plugins/john_hour/policy.py`: membaca sidecar `api_content` saat
  mencocokkan timestamp agar histori giliran tetap utuh.
- `native/host/PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, dan
  `persona.py`: memperbaiki nada grup keluarga (tanpa `"Wkwk"` berulang/CS
  pasif) serta mewajibkan `vision_analyze` (foto grup terbaru) dan
  `web_search` saat diminta riset.

## Aktivasi learning Layer 3 otomatis & study workspace — 2026-11-28 WIB

- `scripts/migrate_knowledge.py`: menambah `sync_knowledge(...)` dan opsi
  `--skip-existing` untuk menyemai kontak (`people/*.md`) dan catatan khusus
  owner (`--owner-ids` -> `facts/*.md`) dari SQLite tanpa menimpa file yang
  sudah diedit.
- `native/scripts/provision_host.py` dan `native/scripts/deploy_host.py`:
  menyetel `JOHN_LEARNING_ENABLED="1"` pada `.env` profil `default` dan `owner`
  bila belum diisi (menghormati penonaktifan manual `'0'`, dengan rollback
  byte-persis), serta menyemai SQLite `contacts`/`notes` (`skip_existing=True`)
  saat aktivasi rilis di VPS.
- `.gitignore` dan `.dockerignore`: mengabaikan workspace belajar lokal
  `learn-john-mustard/` agar tetap lokal tanpa masuk arsip rilis VPS.
- Legacy `src/db.js` (`formatTodoList`) tetap tidak menampilkan
  `item.description` karena `src/llm/tools.js` menyimpan raw prompt WhatsApp di
  kolom itu dan `tests/db.test.js` mensyaratkan `!briefList.includes(promptText)`.

## Larangan em dash di persona John — 2026-11-28 WIB

- Menambahkan larangan eksplisit memakai em dash (`—`) dan en dash (`–`) di
  balasan chat WhatsApp pada `native/host/PERSONALITY.md` (disinkronkan ke
  `native/host/SOUL.md`), dan mengganti em/en dash pada prose
  `PERSONALITY.md`, `SECRETARY_RULES.md`, serta `SOUL.md` agar prompt tidak
  memberi contoh tanda pisah panjang.
- Verifikasi dijalankan pada working tree lokal (belum di-commit/push/deploy ke
  VPS).

## Pemulihan persona John & perbaikan Layer 3 — 2026-11-28 WIB

- `native/host/PERSONALITY.md`, `SECRETARY_RULES.md`, dan `SOUL.md` diringkas dan
  ditulis ulang memakai suara John Mustard asli (panggilan `Lord`/`Mas`/`simas`,
  konteks Karimah & Razita, contoh nada, tanpa jargon DevOps/tree-syntax/internal
  middleware). `platforms.whatsapp.enabled` & claim briefing dipindah ke `OPERATIONAL.md`.
- `persona.py`: memangkas disclaimer kaku per turn, menjaga `facts/` & `inventory.md`
  hanya untuk DM owner (mencegah kebocoran catatan ke grup/non-owner).
- `knowledge/tools/inventory.md`: menghapus daftar fast command `#` yang sudah
  pensiun di runtime native.
- `inbound.py` & `learning.py`: menghapus early return `pending_rewrite` yang
  sempat melewatkan `speaker_prompt`/knowledge/foto, menyelaraskan nama pengirim
  pembelajaran dengan `knowledge.py`, menonaktifkan auto-write preferensi di grup.
- `knowledge.py`, `learning.py`, `provision_host.py`, `deploy_host.py`, dan
  `scripts/migrate_knowledge.py`: mendukung `JOHN_KNOWLEDGE_ROOT` persisten dan
  filter `--owner-ids` untuk ekspor `facts/`.

## Pembersihan root repository — 2026-11-28 WIB

Dokumentasi root dipindahkan ke `docs/` (`AGENTIC.md`, `AI_RULES.md`, `CICD.md`,
`DASHBOARD.md`, `DESIGN.md`, `PRODUCT.md`, `PUBLIC_DASHBOARD.md`,
`SECURITY_BOUNDARIES.md`, `VOICE_CALLS.md`, `VPS_VALIDATION.md`), file Docker
Compose dipindahkan ke `deploy/` (`docker-compose.yml` dan `compose.*.yml`),
dan 14 file `.log` terlacak dihapus (10 di root, 4 di `skills/threadsift/bench/`).
`.gitignore` membuka pelacakan `docs/` dan mengabaikan `*.log`, `.pytest_cache/`,
`.codex-remote-attachments/`, serta `.commandcode/`. Skrip CI/deploy,
`tests/cicd.test.js`, `AGENTS.md`, `README.md`, `FEATURES.md`, `.env.example`,
prompt self-update, serta dokumen operasional diperbarui memakai `--project-directory .`
dan path `docs/` / `deploy/` baru. `.plans/` dipindahkan ke `docs/plans/`, sementara
`.codex-remote-attachments/`, `.commandcode/`, `.impeccable/`, `.pytest_cache/`,
`docs/operations/`, dan `%SystemDrive%` dibersihkan dari repository dan workfolder.

## Redesign 5 layer John — 2026-11-28 WIB

Monolit `native/host/SOUL.md` (348 baris, 23 KB) dipecah menjadi lima layer.
`native/host/PERSONALITY.md` (Layer 1) dan `native/host/SECRETARY_RULES.md`
(Layer 2) kini terpisah dan dibekukan; `native/host/SOUL.md` hanya berisi
gabungan keduanya (225 baris, 13,9 KB). Instruksi operasional (self-update,
deploy, worker, skill, approval coding) pindah ke `native/host/OPERATIONAL.md`
yang TIDAK dimuat ke prompt LLM.

`native/plugins/john/frozen.py` menolak penulisan ke PERSONALITY.md,
SECRETARY_RULES.md, SOUL.md dan quick_lists.py. `workflow_verify` menolak
verifikasi bila diff task branch menyentuh file beku. Skill `john-self-update`
memuat daftar file beku dan batas scope.

Layer 3: `knowledge/` (people, facts, preferences, tools, world, learned) dengan
`scripts/migrate_knowledge.py` untuk mirror SQLite. `knowledge.py` memuat konteks
selektif per pengirim; `learning.py` menulis preferensi, koreksi dan world
knowledge (opt-in `JOHN_LEARNING_ENABLED=1`, tidak pernah menulis people/facts).

Layer 4-5: `plugins/` berisi manifest `plugin.yaml` + README untuk logbook,
vault, google-sheets dan firecrawl; `plugins/_playground/` dengan `_inventory.md`.
Kode Python tetap di `native/plugins/john` agar discovery Hermes tidak berubah.

Renderer terpadu: `quick_lists.py` dan formatter `src/db.js` kini memakai format
yang sama (nomor `_1._`, tanggal relatif `Hari ini`/`Besok`/`H-N` tanpa "Lusa",
warna 🔴/🟡/🟢/⚪, `[TERLEWAT]`, deskripsi tanpa filler, tautan digabung ke
deskripsi, `Berulang` sebagai cabang terakhir, sapaan/penutup waktu). Tag dan
assignee tidak pernah ditampilkan.

Konteks: `inbound.py` menyimpan pending-action per chat (`john_pending_action:`)
dan `src/queue.js` menggabungkan instruksi tanpa isi dengan fragmen berikutnya
lintas debounce window. Pesan perintah `#`/`/` dan pesan panjang tetap niat baru.

Verifikasi: `npm test` exit 0 (seluruh tes Node, module self-test, runner, 11
unittest bridge). Tes Python mandiri lulus: `test_frozen_files`, `test_knowledge`,
`test_learning`, `test_pending_action`, `test_plugin_manifests` (44 tes).
Rilis `5249a546fe839c312cf9b676d9ebc5fc6a74d5ac` sudah di-push dan aktif melalui
`Deploy John Native` run 46105501150: job `test` dan `native` sukses, gate suite
native di VPS lulus, receiver melaporkan requested = active = `5249a54`,
`health: connected`, unit exit 0. Perilaku WhatsApp langsung (tampilan daftar,
pending-action dua pesan, auto-learning) belum diuji lewat chat nyata.

## Contoh Context Project — 2026-11-20 WIB

`john-mustard-hermes` adalah catatan awal di repo private
[RaftFeed/context-project](https://github.com/RaftFeed/context-project).
`using-skill` memuat Context Project pada pekerjaan pertama di proyek aktif.
Permintaan `simpan konteks proyek` memperbarui handoff di repo private.
`PROJECT_CONTEXT.md` tetap menjadi konteks lokal John.

Sesi Codex CLI baru membaca handoff secara otomatis. Uji simpan mem-push
`d05f34f` yang hanya mengubah catatan John, lalu sesi baru membaca versi itu.
Uji identitas HTTPS/SSH, proyek tanpa catatan, cache offline, dan `npm test`
lulus. [Rencana dan hasil uji](docs/plans/context-project-implementation.md).

## GitHub Actions release from main for John native — 2026-11-20 WIB

`Deploy John Native` starts on pushes to main and calls the native-only SSH
receiver after CI passes for that SHA. Pull requests run CI. Manual check still
reads the active VPS SHA and health. A manual deploy is available for retry.
The receiver
checks GitHub main, makes an isolated checkout and runs `deploy_host.py` in
an external systemd user unit. Success requires matching active/healthy
release ledgers, code link and service/bridge health. The four existing
Actions SSH secret names are present. The VPS receiver and matching
forced-command key entry require one-time provisioning documented in
[native/MANUAL_DEPLOY.md](native/MANUAL_DEPLOY.md).

`npm test`, five focused receiver tests and actionlint passed locally. The
initial Actions check reached the legacy forced command, which rejected the
native request. The native receiver was installed and the restricted key was
repointed with a private backup. The subsequent Actions check passed and
reported active release `3695a8c`, WhatsApp connected. An isolated VPS test
run for `bcd3bbc` exposed missing packages under the base interpreter. All
338 native tests then passed using the live service's Hermes dependency
environment. The receiver now validates the selected dependency interpreter
before check/deploy and uses it to call the official deployer. The manual
setup did not activate a release. Verify automatic releases through their
Actions runs and the VPS release ledgers.

## Analisis video WhatsApp — 2026-11-20 WIB

Laporan video grup pukul 22.15 WIB ditelusuri ke dua kegagalan. Bridge sudah
menyimpan MP4. Registry Hermes menolak coroutine `john_attached_video` karena
flag asinkron belum didaftarkan. Sesudah itu, 9Router membuang bagian
`video_url` pada rute Gemini. John memakai bagian yang diterjemahkan
9Router dengan MIME video tetap utuh pada rute tersebut. Akses lampiran tetap
terikat ke chat, pengirim, ID pesan, dan cache yang terverifikasi.
Tes registry mereproduksi error sebelum perbaikan. Lima tes video dan
`npm test` lulus sesudah perbaikan. Klip sintetis melalui tool, 9Router, dan provider VPS
terbaca sebagai merah tanpa mengirim ulang video pengguna.

## Persona John lama dan stiker WhatsApp — 2026-11-20 WIB

Owner memilih default gaya John lama serta stiker di DM dan kutipan grup yang
men-tag John. Patokan lama adalah RaftFeed/john-mustard commit `5f27b20`.
`native/host/SOUL.md` memulihkan catchphrase beremoji yang rusak karena encoding,
gaya chat ringkas, serta aturan obrolan keluarga. `native/plugins/john/persona.py`
mengembalikan sapaan dan gaya per kontak terverifikasi. Preferensi lama tetap
tersimpan sebagai catatan. Preferensi baru di DM memakai
`preferensi_komunikasi_john`.

Audit ulang setelah laporan owner menemukan referensi nama di prompt historis
RaftFeed/john-mustard commit `e47e260`. SOUL sekarang menyebut plesetan John
Marston dari Red Dead Redemption sebagai jawaban utama, serta referensi
TikTok dan Kendrick Lamar dari prompt historis jika ditanya lebih jauh.
Permintaan slogan langsung di DM memakai catchphrase beremoji asli.
`npm test` lulus. Uji model dengan pertanyaan sintetis lewat rute owner yang
terkonfigurasi lulus untuk asal nama, pertanyaan lanjutan dan slogan persis.
Uji itu tidak mengirim pesan WhatsApp.

Owner menambahkan humor satiris ke persona WhatsApp. SOUL memakai celetukan
kering tentang absurditas situasi saat obrolan santai dan menjaga empati pada
curhat serius serta kejelasan pengingat dan konfirmasi tugas. Aktivasi memakai
auto-deploy `main` dengan restart resmi. Uji model sintetis menghasilkan
celetukan untuk obrolan rapat dan tanggapan empatik untuk kabar duka.

Bridge sudah mengunduh stiker WebP. Adapter native pada pin `4e724cc` menandai
lampiran stiker langsung sebagai `unknown`. Hook John menyalurkan WebP yang
valid di cache bridge ke vision dengan MIME yang tepat. Kutipan grup memakai
media dari cache chat apabila tersedia. Uji native mencakup stiker DM,
kutipan dengan dan tanpa tag, file hilang dan path di luar cache.
Lihat [docs/plans/john-persona-whatsapp-stickers-spec.md](docs/plans/john-persona-whatsapp-stickers-spec.md).

`npm test` lulus dengan 313 tes Node lulus, satu dilewati, runner lulus dan
11 tes bridge lulus. Tes persona dan WhatsApp yang relevan lulus. Suite native
Linux menjalankan 334 tes dan mengulang masalah lingkungan yang sama dengan
baseline `3695a8c` pada 332 tes: dua kegagalan subprocess digest karena paket
Hermes belum terinstal untuk proses anak dan lima error verifikasi workflow
karena identitas SSH VPS tidak tersedia. Kandidat ini menunggu aktivasi VPS
dan verifikasi percakapan WhatsApp langsung.

## Multi-user daily briefing — 2026-11-14 WIB

Owner requests daily briefing available for all whitelisted contacts in DM.
Briefing expands to iterate over authorized contacts in `contacts` table (DM only,
excluding `@g.us`). Contacts with active todos or upcoming events receive their
own scoped 2-bubble digest; anti-spam skips contacts with no active items.
Daily claims and delivery outcomes are tracked per-recipient (`john_briefing_claim:<date>:<phone>`),
isolating errors so one contact failure never blocks others. Default schedule is
07:00 WIB; whitelisted DM users can configure custom delivery times via DM, which
schedules an isolated cron job (`john.daily_briefing.<phone>`). Reconcile reminders
remains owner-only. All 313 native tests passed.

## WhatsApp-native self-update readiness — 2026-11-14 WIB

Owner wants ordinary John changes handled through owner WhatsApp DM, with native
Hermes tools and optional OpenCode. Existing owner approval policy remains intact.
Root cause of default checkout Git failure: SSH chose another identity; the
existing repository-scoped key works. Set only local core.sshCommand in the VPS
checkout to the verifier's existing safe identity/options; private old value
saved. Default-shell remote read and push dry-run passed; no branch created,
key contents read/copied or remote source work changed.

New owner-only john-self-update skill gives native edit/test/checkpoint/Git and
detached official deployment procedure, with native cron follow-up after restart.
SOUL routes self-update work to it; official deployment installs it as a managed
link with rollback, provisioning includes it. OpenCode remains optional. Tests,
exact Git/deploy proof, no competing writers, unknown-effect reconciliation and
owner boundaries stay mandatory. This is procedural guidance for existing native
tools, not a new durable native worker or an atomic deploy/notification engine.
Model/transport outages may still require external recovery.

npm test and all 304 native tests passed, including new-skill installation and
rollback checks. Release `a42fcc3` pushed and active through official external
deployment, whose 304-test gate passed again. Both ledgers/code match, service
active NRestarts=0, bridge connected queue zero. Both profile configs byte-unchanged;
native skill_view discovery passed and installed skill hashes match. Default
checkout Git remote read works without extra overrides; pre-existing work preserved.
Initial incremental bundle lacked server prerequisites; full bundle import solved
this without touching its checkout/branch. No WhatsApp messages sent.
Skill discovery/Git readiness do not prove actual incoming WhatsApp coding,
completion after restart or notification receipt; a real owner-DM acceptance
request remains necessary.

## Owner coding approval implementation — 2026-11-14 WIB

Owner requested implementation of the interview specification. Live logs at the
screenshot time showed two reviewer timeouts then escalation; both profiles used
smart mode with no explicit approval route/policy. Owner had three broad permanent
script/config/service grants. Native smart_policy and auxiliary.approval are
supported; no upstream patch is needed. Official deployment now applies owner-only
settings with exact-byte config rollback; provisioning shares the settings. SOUL
explicitly continues routine coding without another "continue" prompt. Known broad
grants are removed so risk review remains; unrelated grants are preserved.

Reviewer: Flash Low via existing loopback gateway, 20s per attempt, low reasoning
and extra_body 16-token cap. Native default none becomes unsupported MINIMAL on
Flash; native custom routes also omit the top-level token cap. Main/delegation
models and non-owner config stay unchanged. Failures/uncertainty still escalate;
guardian has operator policy and command effects rather than full task context,
so consequential authorization it cannot establish can still prompt.

Isolated live native assessment approved read-only conflict inspection (6.96s)
and scoped edit (4.55s); escalated reset --hard (6.05s), unrelated service stop
(6.19s) and destructive script claiming consent (8.74s). No assessed commands
were executed. Qoder was unavailable in this session's reviewer probe; native
Flash default reasoning also failed before explicit compatibility settings.
Final candidate validation: npm test passed (313 Node passed, one skipped,
module/runner checks and 11 bridge tests); all 304 pinned native tests passed.
Regression coverage includes native request shaping, hardline blocks, uncertain
and failed reviewer results, profile isolation, and config rollback after partial
write/restart failure or a new turn at activation. Inline security/code review
found no blocking issues; changed Python files compile; git diff --check passed.
Release `b00261bb557bf9b16b28f1a11222e598c0829c63` pushed and activated via
official external deployment, whose 304-test gate passed again. An isolated
bundle-backed source repository preserved the VPS checkout's pre-existing work.
Readback confirms active/healthy ledgers and code match, service active with
NRestarts=0, WhatsApp connected with queue zero, and installed SOUL matches in
both profiles. Default profile config is byte-identical to the private snapshot;
owner semantic changes are only approvals.smart_policy, auxiliary.approval and
command_allowlist (the three broad grants removed). Installed real native
reviewer approved conflict inspection in 6.55s and escalated destructive reset
in 5.67s; no assessed commands were executed. Main/delegation models, transport
and caller permissions remain unchanged. Actual incoming WhatsApp coding
acceptance remains untested; reviewer uncertainty/outage can still prompt.

## Owner coding approval interview — 2026-11-14 WIB

Owner selected routine coding without repeated confirmation in private owner DM;
destructive actions and consequential changes outside the task still require
confirmation. See [docs/plans/owner-coding-approvals-spec.md](docs/plans/owner-coding-approvals-spec.md).
Screenshot flags a Python heredoc and shows a five-minute approval timeout;
provisioning sets smart mode. Deployed config/classifier were not inspected.
This checkpoint records requirements only; no approval/runtime behavior changed.
Documentation verification: npm test passed (313 Node tests passed, one skipped,
module self-checks, runner checks and 11 bridge tests); git diff --check passed.

## Concise daily-briefing failure notices — 2026-11-13 WIB

Owner requests a brief human notice instead of cron traceback/CLI guidance.
John plugin wraps only the native failure-copy and repeat-nudge boundary for
no-agent john.daily_briefing. Unknown delivery says unconfirmed/not resent to
avoid duplicates; other failures say no confirmed send and details saved. Raw
native errors, run status, logs and unknown-send claims remain unchanged. Already
confirmed daily sends remain native idempotent no-ops; no false sent claim.
Other cron jobs keep native wording. No upstream files/config/schedule changes.
Actual native summarizer regression checks short text, scope, idempotence and
absence of traceback/path/CLI instructions. npm test and 298 native tests passed;
Release `1a2e0e1` pushed and active via official external deploy, whose 298-test
gate passed again. Both ledgers match; installed native summarizer returns the
short unconfirmed wording. Profile configs unchanged; service active NRestarts=0,
WhatsApp connected queue zero. No messages sent or claim/schedule changes.
Live failure-notice receipt remains untested.

## Qoder fallback selection — 2026-11-13 WIB

Owner replaces Sonnet with Qoder DeepSeek V4 Flash for parent and delegation
fallbacks. Exact inspected 9Router provider alias/model is qd/dfmodel, registry
display DeepSeek-V4-Flash. High remains main; account rotation/cooldown and 105s
High timeout unchanged. No router/account/credential or transport changes.
Live direct no-tools marker probe on qd/dfmodel succeeded in 1.22s; response model
was generic auto, so this proves route availability rather than independently
attesting upstream model identity. Qoder executor uses server-fetched model_config
for the selected canonical key. npm test and 297 native tests passed.
Release `d9792fc` pushed and activated through the official external deployer;
297-test gate passed again. Active/healthy ledgers match, service active
NRestarts=0, bridge connected queue zero. Independent readback confirms both
profiles parent/delegation fallbacks only qd/dfmodel; main remains High, default
WA true/owner false. Semantic comparison verified only the two fallback arrays
changed. Native isolated no-tools/non-persisted Hermes probe selected qd/dfmodel
and returned its marker in 6.50s. No outgoing WhatsApp probe. This verifies
requested route/native compatibility, not upstream model identity or a forced
end-to-end main-failure transition.

## Fast briefing status and distinct fallback — 2026-11-13 WIB

Owner live acceptance confirmed combined lists, quoted numbering and a delivered
new reminder. Briefing status took minutes during provider failure, retried High
through a second endpoint and called an unknown delivery definitely unsent.
Exact owner-DM briefing status requests now use the admitted deterministic reader,
native cron/store status and fixed Indonesian wording without a provider call.
Unknown means unconfirmed/reconciliation, not definitely unsent. Non-owner/group
requests cannot access the status. Other intents retain normal model routing.

Versioned fallback is now distinct Sonnet only; Flash High stays the default.
Use upstream-supported per-model custom provider request/stale timeout of 105s,
with headroom above router's two 45s slow-account attempts. Account cooldown and
partial-output no-replay remain unchanged. This is a per-attempt/stall budget,
not a total multi-tool conversation deadline. No upstream source patch required.

npm test and 297 native tests passed. Native resolver honors explicit 105s over
default context/reasoning floors; exact-status regression requires no host/model
calls and denies group access. Release `1892cc9` is pushed and active through
external official deploy; its 297-test gate passed again. Both ledgers/code match,
service active NRestarts=0, WhatsApp connected queue zero. Semantic comparison
verified only the fallback list and High per-model timeout values changed in both
profiles. Independent readback confirms High default, sole Sonnet fallback,
request/stale=105 and sole default WA connector. Installed direct status returned
in 0.033s with correct unconfirmed wording (not an incoming-chat latency SLA).

Owner-authorized labeled two-part acceptance ran through real native cron at
19:52 WIB using a private consistent business DB copy with isolated test claims.
Both todo_sent/event_sent true; job completed once, last_status=ok, no reported
error. Transport confirmations do not prove phone receipt. Original live unknown
claim hash unchanged; live schedule unchanged. Private test copies/evidence remain
outside Git. User can verify UJI BRIEFING 1/2 and 2/2 in the owner chat. No unknown
production send replay and no messages to another recipient.

## Response audit fixes — 2026-11-13 WIB

Four confirmed audit findings addressed in John integration, without editing the
pinned Hermes core. Scheduled agenda/task/reminder text uses the same plain-text
sanitizer as lists, neutralizing MEDIA/Markdown/local paths while retaining web
URLs and original stored data. Task reminder status includes only enabled,
non-exhausted native cron jobs. Quick-list references store bounded text hashes
and whole ID maps, retain old exact-text lookup compatibility, and cannot suppress
a successful list if snapshot persistence fails.

Official deploy checks both profile foreground registries after tests and again
before restart. Active/invalid state defers; a turn appearing after release setup
rolls back files/code without stopping or restarting the running gateway. This is
a point-in-time barrier, not an atomic admission drain. No media-policy config or
legitimate attachment/export capability changes.

Verification: npm test passed. Native tests cover actual Hermes attachment and
bare-file extraction, unchanged stored message, paused/exhausted jobs, repeated
large lists, failed snapshot writes and busy-deploy rollback. All 295 native
tests passed. Release `c0daacb` is pushed and active through official external
deployment, with the 295-test gate repeated successfully. Active/healthy ledgers,
code link and installed quick-list hashes match. Both profile configs are byte
unchanged; service active, NRestarts=0, bridge connected, queue zero. Independent
installed-code fixture replays confirm zero parsed/accepted injected attachments,
large list display succeeds, paused reminder enabled=false and no active job IDs.
No outbound WhatsApp probes or business data changes. Real incoming/list/reminder
receipt remains for user acceptance; original private server-only commit preserved.

## Explicit briefing failures and fresh-process initialization â€” 2026-11-13 WIB

Production 18:10 briefing dispatched at 18:10:59 but exited empty/zero after
first-send rejection, leaving todo_claiming without a receipt. Prior isolated
sender verification initialized the wrapper before sending and missed that cron
scripts start fresh. Generated scripts now call _digest_main, which initializes
shared delivery before the first send and exits nonzero on failed/blocked/error
outcomes. Core persists stable per-day status/error/part; john_briefing status
also exposes historical unknown claims as blocked, with reconciliation required.
Unknown claims remain intact; no silent retry or manual guard deletion.

Configure pins failure_deliver to the authenticated owner chat, retaining local
successful delivery (two bubbles). Official deployment upgrades existing managed
digest entrypoints atomically and restores them on rollback; schedules/data/claims
are not rewritten. SOUL distinguishes schedule/skill/commit from actual delivery
or deployment. Existing unactivated server-only formatting commit is preserved.

Fresh-process tests use native cron's actual launcher, synthetic owner profiles
and replaced transport: first-send/two-part success, duplicate suppression,
nonzero failure, redacted error and blocked unknown retry. Deployment rollback
tests now include managed scripts. npm test initially hit transient fixture
BRIDGE_UNAVAILABLE; focused test and full rerun passed. Final native suite: 290
tests passed. Release `4e304f8` is pushed and active via the official external
deployer; its 290-test gate passed again. The initial deployment attempt rejected
the copied deployer's CRLF/LF byte difference before mutation; normalized source
was verified, exact committed bytes used, and the second attempt succeeded.
Active/healthy ledgers, code path and installed briefing hashes match. Installed
owner script now calls _digest_main. Service active, NRestarts=0, WhatsApp
connected, queue zero. Profile configs byte-unchanged; native cron update added
only the verified owner failure destination without changing the schedule/local
success delivery. Today's unknown claim is preserved and status explicitly reads
blocked / SEND_OUTCOME_UNKNOWN / reconciliation required. No real outbound test
messages; next scheduled receipt and actual failure-notice receipt unverified.

## Native self-updates by default â€” 2026-11-13 WIB

Owner removed mandatory OpenCode delegation for John's self-updates. Hermes
built-in terminal/file/planning/skill tools are now the default implementation
path, including runtime, renderer and startup changes. OpenCode/john_workflow
remain optional. SOUL, workflow tool description and the installed optional
delegation skill agree. Inspect/reconcile any existing worker before switching
paths; owner-DM authorization, no competing writers, tests, GitHub publication,
official external deploy process and health/rollback checks remain intact.
The external deploy process need not be an OpenCode agent. No model, turn budget,
transport, scheduler, admission or credential settings change.

Verified this task: npm test passed; 286 pinned native tests passed. Reviewed
policy surfaces and unchanged workflow authorization/callers. Release `723ba5b`
is pushed and active through the official external deployer, whose 286-test gate
passed again. Active/healthy ledgers and code link match; both installed SOUL
hashes and the installed optional OpenCode skill match the release. Both profile
configs are byte-unchanged. Service active, NRestarts=0, bridge connected, queue
zero; foreground registry empty. No outbound probe or business/cron mutations.
Live owner-DM self-update behavior still requires acceptance. Prior mandatory
workflow statements below are historical and superseded by this owner decision.

## Scheduled delivery repair â€” 2026-11-13 WIB

Screenshot report confirmed by production journal: owner cron delivery failed
with WhatsApp not configured/enabled. Owner-disabled is intentional to prevent
duplicate ingress; a chat-side attempted fix changed owner enabled to true.
Native external cron workers have no shared live adapter, and the digest's
native send tool checks profile enablement before selecting transport.

`john.shared_delivery` installs outbound-only adapters at plugin discovery
(including external cron workers). Only the exact routed owner home, current
owner aliases and an enabled exact primary route may reuse primary's configured
local bridge. Config is copied/context-scoped; no persistent enablement or second
connector. Other profiles/targets retain native denial. Receipt/unknown replay
guards and scheduler remain native. Existing schedules need no rewrite.

Managed `agent.max_turns=8` bounds previously unlimited foreground loops, while
technical work originally used the workflow (now optional above). SOUL starts missing-briefing diagnosis
with status, forbids enabling owner WA and repeated restart approval prompts
for already-authorized repairs. Model remains Flash High. See
`docs/plans/reminder-delivery-spec.md` for agreed scope and acceptance boundaries.

Verification this session: npm test passed, 286 pinned native tests passed on
the VPS with synthetic transport. Regression reproduces disabled-owner error
before wrapping and checks successful resolution, denied unrelated targets,
unchanged owner config, idempotence and context reset on send exceptions.
Read-only production probe authorized all seven normalized owner aliases.
Release `5b10fde` is pushed and activated through official deploy_host.py in a
separate systemd unit; its 286-test gate passed again. Both release ledgers,
code link and installed shared-delivery hashes independently match. Service
active, NRestarts=0, primary bridge connected, queue zero. Native setters changed
only max_turns to 8 in both profiles and owner WA back to false; semantic
comparison verified all other config values unchanged. Foreground registry was
empty, including a fresh check at the restart boundary. Exactly one enabled
owner daily briefing remains at 07:00 WIB; historical delivery errors are retained.

An isolated fixture used the installed native send_message tool, actual owner
target resolver and disabled-owner config, replacing only transport and transcript
mirror: it selected enabled primary bridge 3010, succeeded and restored the owner
context. No outbound probe or replay of missed/unknown deliveries. Actual next
scheduled WhatsApp receipt and incoming response latency remain unverified;
eight turns is an iteration bound, not a whole-response latency SLA.

## Flash High selected â€” 2026-11-13 WIB

Owner now selects Flash High. Versioned default and regression expectations use
`ag/gemini-3.8-flash-high`; account latency policy and native model-ban exemption
cover both Low and High, preserving 45s first-response / fixed three-hour account
cooldown / two-slow-attempt bounds. No worker, transport, alias or credential
changes. npm test passed; 284 pinned native and nine router tests (including the
copied compiled runtime) passed. Pushed release `be9960f` activated through the
official external deployer, whose 284-test gate passed again. Both live defaults
are High, with every other config value unchanged (20 aliases each; default WA
enabled, owner disabled). Native no-tools/non-persisted probe confirmed effective
High and expected marker in 22.53s without model fallback. Service active,
NRestarts=0, bridge connected, queue 0. Coolify recreated the router with the
updated read-only helper; installed hash matches the release. All provider/account
identities and router settings still match the prior snapshot, including 14 active
AG accounts. No outgoing WhatsApp probe; incoming chat latency remains untested.
Documentation-only follow-up does not require runtime redeployment.
Earlier Low checkpoints below are historical.

## Flash Low account fallback activated â€” 2026-11-13 WIB

Reviewed release `0b8492d` is pushed on main and activated through the official
external native deployer. Active/healthy ledgers and code link match; deployment
ran 284 native tests successfully. Both profiles now use Flash Low through the
native setter. Independent semantic comparison confirms every other config value
unchanged: 20 aliases each, default WhatsApp enabled and owner transport disabled.
Service active, NRestarts=0, bridge connected and queue empty.

Coolify's persisted service definition pins inspected 9Router 0.5.116 image bytes
and mounts the helper plus three guarded compiled chunks read-only. Recreated
container readback verifies all four hashes/mount flags. Original data mount,
environment, command, ports, networks, provider/account identities and router
settings match private pre-activation snapshots; 14 Antigravity accounts remain
active. Exact Low rotates after 45s without meaningful first output, with a fixed
three-hour account cooldown; two slow attempts then 503. Existing model
availability fallbacks remain; this is not a 90s whole-conversation guarantee.

Isolated HTTP acceptance using synthetic data passed first-slow/second-healthy,
two-slow/third-untouched, client cancellation without penalty, and explicit
partial failure before DONE. Production timeouts were not shortened. Direct
requested-Low probe passed in 3.17s; isolated non-persisted native agent confirmed
effective `ag/gemini-3.8-flash-low` and expected marker in 3.18s, with no fallback
or WhatsApp message. These are single short probes, not a chat latency SLA.
Root npm test passed independently: 313 total Node tests, 312 passed, one copied-
runtime fixture skipped locally, plus module/runner checks and 11 bridge tests.
The eight router tests including that compiled fixture passed on the VPS.
Actual incoming WhatsApp acceptance is still untested. Private operational
evidence stays outside Git. Documentation-only follow-up requires no redeploy.

### Implementation checkpoint (historical, superseded by activation above)

Task branch `codex/flash-low-account-fallback` from `80fb9d6`; implementation only,
no production/config/service mutations or outgoing messages. Versioned parent
default is Low; live profiles still require native setter activation. Workers,
delegation, aliases and transports retain prior contract. Exact managed Low skips
native model cooldown (including stale persisted bans); other model policy stays.

Read-only 9Router 0.5.116 inspection traced chat route to compiled chunks 9489,
8895 and 238, connection merge store in 9100. No inspected supported setting
implements requested meaningful-first-response rotation. Minimal hash/version
guarded overlay adds 45s deadline, abort, dedicated persisted account field via
existing transactional store, three-hour cooldown without escalation, same-model
rotation, maximum two slow attempts/request then 503 with third untouched.
Cancellation has no penalty; output/tools committed once, partial failure closes
explicitly. No direct live SQLite writes. Details/activation/rollback:
`native/router/ACTIVATION.md`.

Verified this session: final `npm test` exit 0: 313 Node tests, zero skipped,
module checks, runner integration, 11 bridge tests. Pinned native suite with
dependency interpreter and HERMES_SOURCE/PYTHONPATH bootstrap: 284 passed, exit 0.
Eight router tests include actual copied compiled account loop, selector,
executor expression and store normalization with synthetic accounts. All three
patched compiled chunks parse. Initial fixture extraction/mock failures corrected;
initial native interpreter path was invalid, corrected to known dependency runtime.
No dependencies installed. Inline review traced native guard/provision/deploy and
compiled router callers. Full mounted HTTP-path/live acceptance remains pending;
fixture verification is not production activation proof. Root review, main
integration and explicit resume precede official deploy/Coolify persistent overlay
and model.default-only native setter for both profiles. Safe zero-active-turn
barrier and exactly-one-WA verification required before later restarts.

## Workflow and daily briefing activated â€” 2026-11-12 WIB

Reviewed workflow fixes 1f3c686 and briefing release 8f80648 were pushed to main
and activated through official external deployment units. Independent readback
matched active/healthy ledgers, exact code release and both installed SOUL files;
service active, NRestarts=0, WhatsApp connected. Final deploy ran all 282 pinned
native tests successfully. Build checks passed npm test (305 Node, module checks,
runner integration and 11 bridge tests). Both profile configs remain unchanged:
Flash Medium, 20 aliases each, john_hour, default transport true/owner false.

Owner selected 07:00 WIB daily, changeable through john_briefing configure.
Live readback verifies exactly one enabled john.daily_briefing no-agent job,
schedule 0 7 * * *, next run 2026-11-13T07:00:00+07:00, deliver=local because
the script uses native send_message_tool for two ordered bubbles (todo, events).
Live reminder reconciliation succeeded for one future-deadline todo and four
future events; current H-1/start jobs active, retired versions remain paused.
Past one-shots were skipped. The superseded legacy daily scheduled-action row
was archived by setting completed after a private backup; no records deleted.

Owner live read-only acceptance confirmed lists arrived but exposed a previously
removed meeting URL. Transcript tool evidence showed a prior formatting edit
removed the URL from the stored event. Restored only the proven original link,
kept original record/time, and independently verified separate Link Meet rendering.
Formatting-only requests now explicitly forbid data/URL mutations. Original owner
secretary skill remains intact. Status tool honestly returned no stored technical
jobs. No outgoing test messages were sent by this session.

Implementation, deployment and schedule readback are verified. Actual 07:00
receipt, two live technical jobs/steering, and live restart/resume acceptance are
still pending; fixtures and connected health do not prove those outcomes. Earlier
pending-activation checkpoints below are historical. Final release code is
8f80648; documentation-only checkpoints do not require a runtime redeployment.

## Daily briefing dan H-1 reminders checkpoint â€” 2026-11-12 WIB

Task branch `codex/daily-digest-reminders-20261112` menambahkan:

**H-1 event reminders (mandatory independent)**
Setiap event kini selalu mendapat H-1 reminder di `event_atâˆ’3600000` terlepas dari
`remind_at` custom. Stage baru `h1` di `emit_agenda` / `AgendaCron._sync`. Tidak ada
duplikat jika custom = H-1. `TaskCron` tidak lagi membuat stale early job ketika
deadline < 1 jam dari sekarang.

**Daily briefing (`john_briefing` tool)**
Owner DM only. Dua bubble WhatsApp: todos aktif lalu events masa depan. Delivery:
`exclusive_lock`, claim-before-send, replay-unknown-aborted, skipped â‰  sent. Target
diverifikasi terhadap `JOHN_OWNER_IDS` saat eksekusi (bukan alias lama). Cron
`deliver=local`, `no_agent=True`. Default 07:00 WIB, bisa diubah owner kapan saja
via `configure`; `active=true` hanya ketika cron berhasil dikonfirmasi.
`_WA_MAX_CHARS=3000` (konservatif, reserve transport prefix WhatsApp 4096).

`reconcile_reminders`: iterasi todos/events aktif owner; derivasi exact versioned job
names dari `john_native_agenda:{id}` (generation + revision + stage); resume hanya job
paused future exact-name; skip exhausted/old-revision/past-stage; `aggregate_ok`
monotone AND; stable error codes tanpa path/secret.

**SOUL diperbarui**: instruksi `john_briefing` (configure/status/pause/reconcile) dan
kebijakan tautan acara â€” formatting requests TIDAK BOLEH mutasi URL tersimpan.

**Checkpoint verifikasi (sesi ini â€” corrective commit):**
282 tes native lulus. npm test exit 0 (Node TAP, module self-tests, runner, 11 bridge).
Tidak ada pesan WhatsApp dikirim; tidak ada perubahan produksi/deploy.
Root review/aktivasi dan live acceptance masih pending.



Kegagalan setup supervisor kini persisten dalam evidence workflow yang sama;
status berikut tetap menampilkan supervisor belum aktif dan tindakan operator,
tanpa menyarankan pekerjaan duplikat. Re-ensure pesan yang sama melakukan merge
transaksional atas evidence terbaru dan hanya menghapus blocker scheduler setelah
sukses; bukti worker dan barrier antrean dipertahankan. Implementasi/aktivasi sudah
diotorisasi owner; berikutnya root review/aktivasi, bukan izin rutin tambahan.
Checkout saja; tidak ada main/deploy/produksi berubah. Hasil gate koreksi dicatat
sebelum commit.

## Workflow continuity checkpoint â€” 2026-11-12 WIB

Task branch menambahkan status owner DM read-only (tanpa membuat DB kosong),
judul/goal/steering terbatas, state/stage Indonesia, evidence allowlist dan delivery
unknown. Target exact ID/judul atau sole-active; ambigu meminta klarifikasi.
Active status mempertahankan head antrean; recent mencakup terminal. Resume
mengikuti max_attempts aktual; cron gagal tetap mengembalikan saved=true dan ID.
Verifier menyimpan baseline/has_change agar baseline bersih bukan bukti commit/push.
Kontinuitas melalui retrieval tool terautentikasi, bukan hook pre-authorization.
SOUL/skill mendahulukan workflow untuk semua self-update, termasuk patch kecil;
routing model tetap kebijakan, bukan hard enforcement bahasa alami.

Formatter bersama kini dipakai jalur exact dan field display tool list tanpa
mengubah result/ID/filter. Header mempertahankan bracket, tanggal tanpa prefix
relatif, wrapper Meet/Zoom dihapus hanya pada tampilan. Sanitasi MEDIA/file memakai
tanda baca terlihat agar bertahan melalui formatter WhatsApp upstream aktual.
Regresi menemukan dan memperbaiki nama class adapter fixture serta path dalam
file URL; final pinned suite **225 passed**, exit 0, termasuk tanggal occurrence
recurring pada shared display dan URL web berpath home/tmp yang tetap utuh.
Kontrak handoff kini menjelaskan fast-forward main dan deploy resmi hanya jika
aktivasi termasuk izin tugas asli; tugas ini tetap root-review dahulu.
Gate npm kedua lulus: **305
Node**, module self-tests, runner integration, **11 bridge**, exit 0; gate akhir
setelah koreksi sanitasi juga lulus dengan count yang sama, exit 0. Review inline mencakup caller,
auth-before-home, SQL parameter, evidence dan batas transport. Dokumentasi aktivasi
63bc402 historis direkonsiliasi; perubahan ini belum dideploy. Root review/main
integration/deploy resmi dan incoming owner acceptance masih pending. Tidak ada
live profile/skill/config/data/history atau pesan WhatsApp diubah/dikirim.

## Renderer checkpoint â€” 2026-11-12 WIB

Formatter daftar native kini memakai header/judul miring, nomor N., tanggal
Indonesia WIB, deskripsi maksimal 90 karakter dan tautan acara terpisah; assignee
tidak ditampilkan. Sumber kebijakan: `native/plugins/john/quick_lists.py` dan
`native/host/SOUL.md`. Data asli, scope dan snapshot nomor tetap dipertahankan.
Perubahan hanya checkout tugas; runtime/skill owner tidak disentuh. Gate sesi ini
lulus: 10 tes quick-list pinned, npm (305 tes Node, module self-tests, runner
integration, 11 bridge tests), exit 0. Import bootstrap awal gagal karena
PYTHONPATH belum mencakup pinned source; invocation terkoreksi lulus. Live
WhatsApp masih pending.

## Verified correction handoff â€” 2026-11-11 UTC

Root-reviewed corrections now pass 21 workflow/config/concurrency tests and full
pinned native suite (214 tests). Full `npm test` passed with Node22 and external
runner-test virtualenv: 305 Node tests, module self-tests, runner integration,
11 bridge tests. Initial native invocations failed from missing bootstrap/home
and Node22 PATH; corrected invocation passed without dependency changes.

Verifier checks real subprocess exits and Git state, rereads main after gates,
and rejects stale deployment ledgers predating task baseline capture, mismatched
healthy/active ledgers, wrong release path and disconnected service/bridge.
Operator `--finish` reruns those gates; supplied worker JSON cannot authorize
completion. Regression tests cover stale ledger, remote drift and forged done
receipt. Startup recovery and managed config preservation are covered by isolated
native tests; no live profile/transport/alias edits were made. Historical selective
readback remains 20 aliases per profile, not a new live acceptance claim.

Correction is for root review and exact-SHA push using cumulative checkpoint
bundle. No push or deployment performed in this correction session. Full ALL6
live worker/WhatsApp acceptance remains pending pushed deployment; fixture success
does not establish delivery or owner-request semantic acceptance. Verifier and
worker share the existing non-root service identity; receipts are operational
checks, not an OS security boundary against a malicious host-capable worker.

## Root review repair checkpoint â€” 2026-11-11 UTC

Root reported importing `dd2f08f` and `0aabc57`; only `dd2f08f` push independently
verified. Fixed OpenCode1.19.3 greedy `--file`: static positional message now
immediately follows `run`. Actual no-tools CLI probe exit0 returned
`WORKFLOW_ARGV_OK` with no tool events; session `ses_e361587caffeSCZ6ZtVu6jExoD`.
Existing `.ssh/john-native-github` identity read intended remote main `dd2f08f`
and dry-run task-branch push passed. Default SSH identity reproduces repo-not-found;
no credentials/config changed. Worker/verifier now explicitly choose existing key.

`workflow_verify.py` independently runs bounded npm/native subprocess gates,
reads baseline/local/remote Git SHA, and checks official deploy ledgers/code link,
service and bridge health for runtime changes. Normal stopped workers can finish
automatically when gates prove completion; no worker done text consumed. Read-only,
unpublished unchanged-baseline attempts may automatically retry next model once;
uncertain shell/write effects remain blocked. Gateway restart always waits for
explicit owner resume. Worker JSON stdout is captured per attempt; distinct
completed read/test tools supplement Git progress, duplicate events do not reset
600-second idle window; systemd runtime remains 1800 seconds. Resource ceilings
remain configurable, not measured SLAs. Final checks recorded above.

## Workflow implementation checkpoint â€” 2026-11-11 UTC

Owner authorized all six workflow improvements in `docs/plans/john-workflow-spec.md`.
Implementation plan: `docs/plans/john-workflow-implementation.md`; operational and
acceptance contract: `native/WORKFLOW.md`. Isolated clone from verified main
`8780fb1` preserves active release and shared checkout.

First configuration increment reconciles versioned `native/model_tiers.json`
default with selective live readback: both profiles use Flash Medium, default
transport enabled, owner transport disabled, 20 aliases each. Provisioning now
reads managed models/transport from one helper; persona no longer asserts Low.
Existing profile configurations were not changed. Workflow bounds are configurable
resource ceilings, not measured chat SLAs. Test environment is separate from
releases/Hermes managed dependencies; only missing runner-test dependencies were
installed in isolated virtualenv after inspecting host and runtime environments.

Session checks: full `npm test` passed with Node22 and isolated test interpreter:
305 Node tests, module self-tests, runner integration and 11 bridge tests. Pinned
native suite passed 198 tests at initial queue prototype checkpoint; further
integration tests are recorded in subsequent checkpoint. All transport/model
tests are fixtures/native imports, not live WhatsApp delivery. Push awaits root's
credentialed bundle transport because VPS key targets wrong GitHub repo; production
deploy and incoming WhatsApp acceptance remain pending.

### Workflow integration verification checkpoint

`john_workflow` now stores technical jobs in native Kanban plus same-store
extension tables. Native cron supervises one external systemd OpenCode build
worker; blocked native task status excludes competing dispatcher. Serial head
barrier, restart stop/wait, explicit reconciled resume, transport-message dedup,
same-job steering and transition-notice claims are deterministic. Host startup
fences interrupted workers before gateway starts. Secretary business tools and
reminder data paths remain independent. See `native/WORKFLOW.md` for operator
reconciliation/completion evidence and limitations.

Integration tests exercise real pinned native Kanban/cron in temporary profiles,
held technical claim with ordinary business mutation/reminder output, model
catalog rejection, bounds, group rejection and restart stop fixtures. They do not
launch a real engineering worker, send WA, or verify model task success. Generic
test/push/deploy effects require independent operator reconciliation; worker prose
is insufficient to finish/retry. No runtime config, credentials or business data
changed. Production activation and full WhatsApp acceptance remain pending root
push verification.

Final candidate checks: full pinned native suite **206 passed**, including 13 new
workflow/config/concurrency regressions. `git diff --check` passed. Full npm gate
above passed in this session; no Node or legacy Python changes followed it.
Review corrected native cron destination syntax, worker liveness unknown handling,
restart fence, origin alias preservation and paused/duplicate supervisor handling.
Runtime acceptance is incomplete: automatic alternative attempt requires safe
operator effect reconciliation, arbitrary worker receipts are not independently
attested by automation, and real systemd/model/WhatsApp path has not been exercised.
Do not describe all six improvements as accepted or deploy this candidate merely
because isolated suites pass. Next: root push verified commits, then bounded live
worker/WA acceptance and remaining automation integration under original scope.

Checkpoint: 2026-11-04 (Asia/Jakarta). Ringkasan ini adalah pintu masuk konteks;
kode dan bukti verifikasi tetap perlu diperiksa untuk pekerjaan yang akan diubah.

## Tujuan dan perilaku

John adalah asisten pribadi WhatsApp untuk tugas, agenda, pengingat, catatan,
Vault dan logbook dengan salinan pemantauan Google Sheets. Percakapan memakai
Hermes; balasan mengikuti persona Indonesia yang ringkas dan konteks pengirim
terautentikasi. Hak terminal/file host hanya untuk owner DM. Grup memerlukan
mention langsung atau reply ke John; owner di grup tetap memakai hak grup.

## Runtime aktif dan peta kode

- [FEATURES.md](FEATURES.md), bagian amendment 2026-11-04, mencatat runtime
  produksi native Hermes pada user service non-root `john-native` dan official
  WhatsApp bridge. Ini catatan deployment, bukan pemeriksaan live sesi ini.
- [native/plugins/john](native/plugins/john) menyediakan business tools:
  `store.py`/`identity.py` untuk penyimpanan dan scope, `agenda.py`/`jobs.py`
  untuk agenda dan cron, `persona.py` untuk konteks pengirim, serta modul
  Vault, lampiran, logbook, Sheets dan speech.
- SQLite/Vault tetap pemilik data bisnis. Google Sheets adalah salinan satu
  arah; kegagalan sinkronisasi mempertahankan dirty state untuk retry.
- Native cron memiliki pengiriman pengingat, deadline, digest dan retry Sheets.
  Pertahankan tepat satu consumer WhatsApp, penulis data bisnis dan scheduler.
- [native/DASHBOARD.md](native/DASHBOARD.md): dashboard John asli dan login
  Google/Cloudflare Access dipertahankan pada `john-dashboard`. UI Hermes/password
  yang sempat dipasang ditolak pengguna dan dinonaktifkan. Halaman Hermes ditambah
  menggunakan komponen/style John: sesi, cron, memori baca dan info runtime.
  Prompt native dan rekonsiliasi tugas/agenda memakai adapter; MCP/skill registry
  masih konflik dan belum tersinkron native. Lihat dokumen untuk batas fitur.
- `src/`, `hermes_bridge/`, `whatsapp_bridge/`, `runner/` dan konfigurasi Docker
  memuat jalur hybrid/legacy serta kontrak regresi. Banyak bagian README lama
  menjelaskan arsitektur sebelum cutover; jangan menyalakannya sebagai runtime
  kedua. Layer `#` legacy telah dipensiunkan di runtime native.

## Aturan dan keputusan

- Baca [AGENTS.md](AGENTS.md), [docs/AI_RULES.md](docs/AI_RULES.md) dan
  [FEATURES.md](FEATURES.md) sebelum mengubah proyek.
- ADR 001: core Node.js 22+ tanpa dependency npm tambahan. Gunakan built-in;
  operasi Python berat mengikuti batas runner pada jalur legacy.
- Pertahankan skema SQLite, prepared statements, WAL dan migrasi defensif.
  Jangan mengganti nama tabel/kolom atau menimpa data baru saat rollback.
- Bila mengubah kontrak legacy: `#` diproses deterministik di `src/commands.js`,
  debounce FIFO 1 detik di `src/queue.js`, failover 429/503 di `src/rotator.js`.
- Konfirmasi mutasi harus berdasarkan hasil terverifikasi. Penyimpanan,
  pembuatan jadwal dan delivery adalah status berbeda.
- Commit tiap perubahan logis setelah pemeriksaan wajib lulus; push ke GitHub
  sesuai aturan global. Sertakan pembaruan file ini dalam commit yang sama.

## Panduan kerja dan verifikasi

- `npm test` wajib sebelum menyimpulkan pekerjaan; jangan hapus atau lemahkan
  tes lama. [package.json](package.json) menjalankan tes Node, module self-tests,
  tes runner Python dan unittest bridge. Tidak perlu memasang dependency npm.
- Tes native tambahan memerlukan environment Hermes yang cocok dengan
  [native/upstream.lock.json](native/upstream.lock.json); ikuti
  [native/README.md](native/README.md). Set `HERMES_SOURCE`, lalu jalankan
  `python -m unittest discover -s native/tests -v` dalam environment tersebut.
- [native/HOST_MIGRATION.md](native/HOST_MIGRATION.md) menjelaskan cutover,
  bukti historis, backup dan rollback. Jangan menjalankan deployment legacy
  yang dapat menghidupkan kembali consumer hybrid.
- [native/SECRETARY_FLOW.md](native/SECRETARY_FLOW.md) memuat kontrak agenda,
  pengingat terpisah, recurrence, restore dan contoh acceptance WhatsApp.
- [native/PER_MESSAGE_CONTEXT.md](native/PER_MESSAGE_CONTEXT.md) menjelaskan
  konteks pengirim. Rencana migrasi historis berada di `docs/superpowers/`.

## Status dan pekerjaan tersisa

Dokumen cutover mencatat source deployment `4013945`, health connected, 92 tes
native lulus dan suite npm lulus pada saat migrasi. Commit setelah itu mencakup
strict group addressing/persona, konteks per pengirim, serta secretary/agenda
(`254a8af` sebagai baseline awal tugas ini), lalu pemulihan dashboard native
terautentikasi (`f327e33`, masuk dari pekerjaan lain selama tugas ini). Jangan menganggap
source deployment tersebut otomatis sama dengan HEAD terbaru.

Acceptance WhatsApp nyata untuk pesan owner baru dan alur secretary masih perlu
dibuktikan sesuai dokumen migrasi/secretary. Probe pemilihan tool dan tes terisolasi
tidak membuktikan delivery. Integrasi deployment native harus selesai sebelum
mengaktifkan kembali CI deployment legacy; guard `data/native.enabled` menolak
receiver deployment legacy menurut catatan migrasi.

Working tree sudah memuat perubahan `runner/Dockerfile`, tes speech tidak terlacak,
log verifikasi dan banyak folder skill tidak terlacak sebelum tugas dokumentasi
ini. Itu pekerjaan di luar tugas ini; jangan ikut stage atau klaim sudah diverifikasi.

## Checkpoint terbaru

Tugas ini menambahkan skill global `project-context`, routing default pada
`using-skill`, file konteks pertama repo ini dan pointer pada `AGENTS.md`.
Skill membaca konteks saat mulai, memperbarui pada checkpoint bermakna dan
sebelum commit, serta melarang rahasia dan klaim verifikasi tanpa bukti.
Validasi frontmatter `project-context` dan `using-skill` lulus. `npm test` sesi
ini lulus (exit 0): 301 tes Node, module self-tests, tes runner dan 11 unittest
bridge. Setelah pengguna meminta `skill-factory`, skill dilengkapi spesifikasi,
empat eval fixture independen yang lulus, changelog dan review terpisah.
Secret scan skill bersih; `gitleaks` tidak tersedia. Jalur skill/routing telah
diperiksa, tetapi discovery otomatis pada katalog desktop baru belum diuji.
Scope tugas ini instalasi lokal; publikasi repo skill terpisah belum diminta
dan tidak dilakukan. File skill global berada di luar Git repo proyek ini.

## Checkpoint integrasi dashboard â€” 2026-11-04 WIB

User menegaskan style dan semua fitur John asli harus dipertahankan; fitur Hermes
adalah tambahan, bukan penggantian frontend/login. Web John asli telah diperiksa
live: root/UI 200 dan API tanpa JWT 401; gateway WhatsApp tetap connected.
Suite `npm test` setelah perubahan adapter lulus; 117 tes native kandidat lulus
(tidak termasuk tes speech di luar task). Review konfigurasi sensitif dibatasi
field whitelist; auth dan CSRF diuji sebelum adapter. UI lint Impeccable bersih.
Tambahan halaman Hermes telah dideploy dari archive commit-addressed `435d85c`
ke service dashboard terpisah: welcome 200, bundle memuat renderNative, endpoint
native tanpa JWT 401, service dashboard/gateway active dan WhatsApp connected.
Service Hermes SPA/password dan path proxy sebelumnya disabled; John dashboard
enabled untuk reboot. Browser lokal ditolak Work settings, sehingga acceptance
visual setelah login owner belum dilakukan. MCP/skills native tetap adapter
lanjutan yang belum selesai; jangan menyebut seluruh fitur native sudah parity. Commit paralel `435d85c` sudah mengikutsertakan
perubahan task beserta banyak file lain; jangan rewrite atau mengklaim semua
file tambahan tersebut milik task ini.

## Checkpoint owner admission - 2026-11-04 WIB

WA owner gagal sebelum model karena lima route alias cocok bersamaan, bukan
karena sesi percakapan macet. Live config dibackup privat dan diperbaiki melalui
native config setter menjadi satu route owner-dm phone JID. Native matcher
sudah menyamakan alias phone/LID; jangan membuat satu route per alias.
Semua alias owner terverifikasi cocok tepat sekali; grup dan unknown LID tetap
restricted dalam tes admission. Gateway direstart, WhatsApp connected dan
dashboard tetap active. Tidak ada reset history/database. Suite native kandidat:
118 tes lulus, termasuk reproduksi konflik pada guard `_binding` upstream.
Fix provisioning mencegah pengulangan. Detail: native/OWNER_ROUTING.md.
Balasan WA setelah repair belum dibuktikan oleh incoming owner baru.

## Checkpoint scoped mapping - 2026-11-05 WIB

Incoming WA mengungkap error lanjut `profile_mismatch`: route match primary=1
tetapi owner-scope=0 karena folder alias mapping owner kosong. Dua symlink mapping
owner phone/LID yang diverifikasi dua arah sekarang tersedia di kedua profile;
credential pairing tidak disalin. Live scope checks primary/owner masing-masing
[1,1,1] untuk phone/JID/LID; tanpa reset database atau history. Tes reproduksi
owner-scope ditambahkan dan suite kandidat native lulus. `npm test` lulus pada
checkpoint ini. Pesan WA baru setelah perbaikan mapping belum diterima.
Kebijakan rolling-context dan idle rollover 1 jam sedang dikerjakan terpisah,
belum diklaim aktif hanya karena file implementasinya sudah ada.

## Checkpoint hour policy - 2026-11-05 WIB

User memilih kedua kebijakan: rolling konteks 60 menit dan sesi baru otomatis
setelah idle 60 menit. Implementasi memakai context engine `john_hour` dan shim
host native lifecycle (upstream tidak lagi punya time expiry bawaan). Riwayat
tetap diarsipkan, business data/memori permanen tidak dihapus, active turn dan
recovery tidak diputus. Detail, batas turn utuh dan rollback: native/HOUR_CONTEXT.md.
126 tes native kandidat lulus, termasuk plugin loader, hook provider nyata dan
SessionStore rollover dengan history tetap ada; `npm test` juga lulus. Pada
checkpoint sebelum commit, aktivasi konfigurasi dan deployment masih menunggu.

Aktivasi berikutnya selesai dari release `d007259`: kedua konfigurasi profile
memilih `john_hour`, plugin loader live di default/owner berhasil dan seleksi
request teruji membuang contoh pesan kedaluwarsa. Tepat satu owner alias route
cocok di kedua scope. Launcher baru memuat idle shim; suite exact release lulus
128 tes native (termasuk dua tes speech yang sudah di-commit pekerjaan paralel).
Gateway/dashboard active dan WhatsApp connected. Tidak ada pesan WA baru untuk
membuktikan balasan langsung setelah mapping repair. Tidak ada reset history.

## Checkpoint Gemini fallback - 2026-11-05 WIB

Owner meminta Gemini 3.8 Flash High sebagai fallback Sonnet. Kedua profile kini
memiliki native fallback chain `ag/claude-sonnet-4-6` ke
`ag/gemini-3.8-flash-high` melalui custom 9Router, credential key_env dan API
chat_completions. `agent.api_max_retries=1` menghindari jeda 600 detik sebelum
beralih. Katalog authenticated mengonfirmasi ID model high. Probe AIAgent tanpa
tools/persistence benar-benar gagal di primary dan otomatis beralih ke Gemini,
menjawab FALLBACK_OK dalam 3,6 detik. `npm test` lulus; gateway/dashboard active,
WhatsApp connected. Detail ada di native/FALLBACK.md.

Preferensi owner: commit boleh banyak; commit dan push tiap perubahan logis yang
sudah diverifikasi, jangan menumpuk perubahan. Pemeriksaan Git menunjukkan
working tree bersih sebelum task fallback; angka sekitar 89 ribu adalah diff
branch terhadap main yang sudah ter-commit/push, terutama commit paralel 435d85c.

## Checkpoint Flash Low - 2026-11-05 WIB

User mengganti permintaan benchmark semua pool dengan pilihan Flash Low sebagai
fallback, menggantikan High. Primary tetap Sonnet. Kedua konfigurasi live sudah
memilih `ag/gemini-3.8-flash-low`, provisioning mengikuti, gateway direstart.
Probe native yang sama benar-benar berpindah dari primary unavailable ke Low
dan menjawab FALLBACK_OK dalam 3,4 detik. Ini satu prompt pendek tanpa tools,
bukan benchmark seluruh akun/model atau jaminan latensi chat agentic panjang.
`npm test` lulus; gateway/dashboard active dan WhatsApp connected. Perubahan
disimpan sebagai commit logis terpisah sesuai preferensi owner.

## Checkpoint benchmark pool - 2026-11-05 WIB

Semua 30 model chat dari katalog authenticated 9Router diuji dengan prompt
Indonesia pendek identik, streaming 256 token, concurrency 2. Empat model
berhasil dan diulang satu kali (34 request total); 26 gagal karena cooldown,
upstream model not found/unavailable, atau limit free. Routing pool akun tetap
normal, tanpa memaksa akun tertentu atau mengubah model John. Dua koneksi OAuth
Antigravity aktif ditemukan; identitas/credential tidak dimasukkan ke laporan.
Low selesai 3,220/1,898 detik; biasa 4,894/5,973; Medium 6,289/5,299;
High 5,553/6,172. Dua sampel bukan p95 atau jaminan latency sesi tool panjang.
Laporan semua ID dan hasil mentah: reports/2026-11-05-9router-pools/README.md.
Probe stdlib dapat diulang dengan scripts/benchmark-9router.py memakai key env;
3 tes parser/redaksi lulus dan npm test lulus. Tidak ada konfigurasi produksi
yang diubah oleh benchmark. Fallback John tetap Flash Low.

## Checkpoint benchmark ulang VPS - 2026-11-05 WIB

Atas permintaan ulang owner, benchmark dijalankan lagi via SSH di VPS John
168.110.213.231 terhadap loopback 20128 milik VPS, bukan mesin pengguna. Semua
30 model diuji; empat berhasil dan dilanjutkan sampai tiga sampel (38 request).
Median selesai: Low 2,285 detik, biasa 5,078, Medium 5,233, High 6,035.
Sisanya cooldown/unsupported/upstream unavailable. Laporan:
reports/2026-11-05-9router-vps-rerun/README.md. Script sekarang menerima --rounds
1 sampai 5. Tes parser 3 lulus dan npm test lulus. Tidak ada perubahan model
John atau isolasi akun paksa; benchmark melewati pool routing normal VPS.

## Checkpoint kompleks multi-tool - 2026-11-05 WIB

User meminta benchmark pemakaian lebih nyata. Empat varian Flash yang tersedia
diuji masing-masing dua kali, sequential dengan urutan dibalik pada putaran
kedua. Memakai SOUL/schema John, model API/tool calling nyata, tetapi tools
menjalankan fixture in-memory dengan 150 ms per call; tidak menulis data atau
mengirim WA produksi. Skenario membaca tugas/agenda/catatan, dua perubahan tugas,
satu pengingat terpisah dan rencana dua blok fokus tanpa bentrok. Semua delapan
sampel: 3 panggilan model, 6-7 tools, enam state checks lulus; blok fokus juga
diperiksa manual. Low 10,95/11,00 detik; biasa 34,08/35,257; Medium
32,206/27,561; High 49,85/43,297. Bukan latensi penuh Hermes/WA atau SLA.
Laporan/hasil lengkap: reports/2026-11-05-secretary-benchmark/README.md.
Dua tes fixture lulus; npm test lulus. Konfigurasi John tidak berubah.

## Checkpoint Low default / higher worker - 2026-11-05 WIB

User meminta Low menjadi default, bukan hanya fallback, serta penilaian kompleksitas
setiap permintaan dan delegasi jika tidak mampu. Canonical config baru berada di
native/model_tiers.json: main Low; availability fallback High lalu Sonnet; native
delegate worker pinned High dengan cadangan Sonnet, depth/concurrency satu.
SOUL berisi kriteria eskalasi, bukti/hasil wajib diperiksa dan larangan eskalasi
izin/duplikasi mutasi. Grup tetap restricted; delegation ditambah tanpa host tools.
Detail: native/MODEL_ESCALATION.md. Tes kandidat native 128 lulus, npm test lulus.
Probe native nyata: parent Low, child High, toolset kosong fixture, HIGHER_OK 323.
Probe keputusan Low: routine memakai john_tasks; proof kompleks dan deadlock
yang belum terpecahkan memilih delegate_task. Konfigurasi live sudah diset;
deployment SOUL baru dan restart masih menunggu pada checkpoint sebelum commit.

Aktivasi selesai: release `078d940` terpasang, default/owner sama-sama melaporkan
primary Low dan worker High, depth satu; SOUL di kedua home cocok release.
Suite exact release 130 tes lulus (termasuk tes lain yang sudah tracked), service
gateway/dashboard active dan WhatsApp connected. Tidak ada reset riwayat atau
pesan WA synthetic yang dikirim. Keputusan eskalasi tetap kebijakan model dengan
probe contoh, bukan jaminan klasifikasi sempurna untuk setiap pesan mendatang.

## Checkpoint provider recheck â€” 2026-11-05 WIB

Benchmark ulang VPS: 30 model, 44 request pendek; tujuh model berhasil termasuk
Sonnet/Opus/GPT-OSS yang sebelumnya unavailable. Skenario secretary fixture satu
sampel/model semuanya lolos state checks: Low 15,225s, Sonnet 16,419s, Medium
18,983s, Opus 23,140s, GPT-OSS 33,923s, Flash 34,616s, High 45,327s.
Detail/batas: reports/2026-11-05-provider-recheck/README.md. npm test lulus.
Model/config produksi tidak berubah. Cooldown latency 120s/3h/24h masih usulan,
belum diimplementasikan; pisahkan waktu provider dari tool/loop dan hindari replay mutasi.

## Checkpoint non-owner identity repair â€” 2026-11-05 WIB

Live Rima DM uses chat LID and sender phone JID; bridge forward/reverse maps
are mutually consistent. The plugin previously compared numeric strings and
rejected the valid pair before database access. identity.py now accepts exactly
one bidirectionally verified transport pair and scopes phone JIDs plus LID;
owner privilege remains explicit and groups unchanged. No database mutations
or identity guesses. Seven identity tests and 130 candidate native tests pass.
Activation is pending; preserve unrelated live secretary/sharing edits during deployment.

## Checkpoint latency cooldown implementation â€” 2026-11-05 WIB

Approved 120s stalled-model policy implemented in native/scripts/model_latency.py
and host launcher: persistent endpoint/model cooldown 3h, repeated incident within
48h after expiry 24h; no extension from parallel stale requests. Native abort and
fallback retained, tool/turn replay not introduced. Pinned helper contracts added.
Seven-model benchmark remains separate from this policy. Details: native/MODEL_LATENCY.md.
Live-code snapshot plus task overlay passed 140 native tests, including actual
SSE keepalive-only stall -> healthy fallback -> fresh-agent primary skip, with
shortened fixture timeout and dummy credentials. npm test passed. Deployment pending;
live WhatsApp-driven sharing and other changes are preserved by targeted overlay.

Aktivasi hotfix identitas/cooldown selesai pada VPS dengan overlay empat file
produksi dari commit 43b8f69 dan d1c4c0f, backup dan manifest hash privat.
Base code symlink tetap 078d940 karena live release telah mendapat perubahan
John melalui WA; file sharing/SOUL/config/data tidak ditimpa checkout lokal.
Salinan exact live + overlay lulus 140 tes native dan verifikasi source lock.
Gateway/dashboard active, WA connected; state cooldown mode 0600. Probe live
baca-saja: identitas Rima diterima sebagai non-owner, empat alias terverifikasi,
tugas 106 masuk scope dan masih done=false. Tidak ada pengiriman WA atau mutasi
tugas uji. Balasan WA nyata setelah fix belum dibuktikan. Restart menangguhkan
satu giliran aktif (runtime_draining); arsip/sesi tidak dihapus. Sebelum deploy
full release berikutnya, rekonsiliasi perubahan WA/live dengan Git agar tidak
menghapus fitur sharing dan perubahan lain yang belum berada pada branch lokal.


## Checkpoint gateway terpusat â€” 2026-11-08 WIB

Owner meminta client laptop/VPS memakai `https://ai.raftfeed.dev/v1`.
OpenCode kedua host kini memakai domain dan katalog 60 model VPS. Claude Code
laptop serta ekstensi VS Code/Kiro diarahkan ke API Anthropic gateway; provider
alternatif OpenCode tetap tersedia. Codex tetap login OpenAI sebagai default
sesuai pilihan owner, dengan profil `ninerouter` tambahan. Key tidak dicetak.

Kedua profile John (main, fallback, worker, vision/video) serta Hermes umum VPS
memakai domain. Setter konfigurasi native digunakan; env/konfigurasi dibackup
privat. Hermes umum mempertahankan keluarga StepFun melalui ID `nous/...`.
Guard model-latency mengenali domain yang persis diizinkan dan mempertahankan
identitas hash loopback agar cooldown lama tidak hilang. Provisioning dan tier
config ikut diperbarui. Perubahan live berupa overlay kecil, bukan deploy penuh
atau penimpaan perubahan WA/live sebelumnya. Native launcher kini memakai
interpreter dependency environment committed yang telah dipreflight; interpreter
base sebelumnya gagal menemukan environment dependency saat boot baru.

Empat tes latency lulus di VPS dengan source Hermes asli, termasuk hook stale
dan kesinambungan cooldown endpoint; `npm test` lulus. John dan Hermes umum
active setelah restart. Keberhasilan konfigurasi/katalog tidak membuktikan semua
provider mampu menjawab chat; hasil smoke protokol dilaporkan terpisah.

Kiro CLI resmi ARM64 3.1.0 terpasang dan `--version` berhasil; belum login.
Owner memilih CLI setelah kendala IDE pada Ubuntu 22.04/unduhan Linux ARM64.
Dokumentasi terbaru menyebut dukungan ARM64 IDE, tetapi mensyaratkan Ubuntu 24+;
jangan menyatakan semua versi IDE tidak mendukung ARM. Native Kiro/Antigravity
login bukan provider OpenAI-compatible yang otomatis berganti lewat setting Claude.

Smoke setelah migrasi dari laptop berhasil nyata: OpenAI Chat (Flash High) 200
5,5 detik, Anthropic Messages (Sonnet) 200 2,9 detik dan Responses (Sonnet) 200
3,0 detik, semuanya membalas ROUTE_OK. Ini satu prompt pendek per protokol, bukan
benchmark/SLA. WhatsApp John connected; john-native, hermes-gateway dan
john-dashboard active. OpenCode reload laptop berhasil. Backup lokal di
~/.config/9router-migration-backups; backup VPS pada lokasi home yang sama, privat.

## Checkpoint fitur owner VPS â€” 2026-11-08 WIB

Owner meminta melengkapi kemampuan Hermes, termasuk browser/desktop VPS.
Browser lokal Chromium ARM64 145.0.7632.0 dan cua-driver Hermes-pinned 0.21.0
terpasang melalui installer resmi. Owner DM dan Hermes CLI diberi browser,
computer_use, code_execution dan image_gen. Restricted WhatsApp tetap hanya
john/web/clarify/delegation. Coding tetap melalui worker OpenCode yang sudah ada.
Skill `native/skills/vps-browser-desktop` dipasang ke kedua profil owner/CLI;
lihat `native/DESKTOP_TOOLS.md` untuk batas dan troubleshooting.

Launcher desktop mengambil tiga variabel sesi desktop lokal milik UID sendiri,
tanpa asumsi UID 1000 atau alamat D-Bus tetap. Override native mempertahankan
interpreter dependency environment committed. Kedua gateway sudah direstart;
DISPLAY, XAUTHORITY dan D-Bus ada di proses, tiga layanan active, WA connected.
Perubahan live memakai overlay kecil agar perubahan WA lama tidak tertimpa.
Backup konfigurasi sebelum perubahan tersedia privat di host.

Doctor desktop, daftar jendela/AX, screenshot dan auxiliary vision berhasil.
Navigasi browser dan input CDP berhasil; helper fill_input upstream diam-diam
tidak mengisi, sehingga skill meminta verifikasi nilai dan fallback Input.insertText.
Klik native dari proses tes non-interaktif diblokir approval Hermes; input desktop
melalui giliran owner yang disetujui belum dibuktikan. Tidak ada bypass guard.
Image generation nyata menghasilkan PNG melalui ag/gemini-3.1-flash-image di
gateway pusat. Direktori cache model slash diprovisikan untuk mengatasi kegagalan
save upstream. Editing gambar/video generation belum diverifikasi; integrasi
akun/MCP eksternal dan login Kiro tidak otomatis terhubung.

Verifikasi sesi ini: npm test lulus (303 tes Node, self-test/runner dan 11 tes
bridge), dua tes launcher lokal lulus, 136 tes native live-overlay VPS lulus.
Percobaan native pertama memakai Node sistem lama dan gagal fixture; pengulangan
dengan PATH Node 22 runtime lulus. Audit tool availability mengonfirmasi browser,
computer_use, code_execution dan image_gen tersedia. Tidak ada listener publik
pada port debug 9222 saat diperiksa. Pemeriksaan ini bukan jaminan seluruh
provider dan semua integrasi Hermes sudah aktif.

## Pemulihan startup â€” 2026-11-08 WIB

John native gagal startup sejak restart 14.49 WIB karena perubahan live pada
upstream `agent/provider_media.py` menghapus `GENERATED_SUBDIR` dan
`MEDIA_CACHE_MAX_AGE_HOURS`, sementara gateway dan plugin masih mengimpornya.
Kedua konstanta dipulihkan persis dari HEAD upstream; perubahan cache-path dan
plugin image yang sudah ada dipertahankan. Backup file sebelum perbaikan berada
di direktori backup privat runtime, prefiks `startup-repair-20261108T114324Z`.

Impor `gateway.platforms.base.BasePlatformAdapter` berhasil setelah pemulihan.
Service `john-native` direstart dan health WhatsApp kembali `connected` dengan
antrean kosong. Ini membuktikan startup/transport; delivery balasan percakapan
belum diuji dengan pesan nyata. Perbaikan merupakan pemulihan baris upstream
HEAD, sehingga tidak ada diff task-owned untuk dikomit pada checkout upstream;
jangan ikut mengomit atau mem-push perubahan live lain ke remote NousResearch.

Verifikasi pemulihan: npm test lulus (303 tes Node, self-test modul, runner dan
11 tes bridge); pemeriksaan ulang menunjukkan PID dan penghitung restart tetap
sama, service running dan WhatsApp connected.


## Multi-user secretary checkpoint â€” 2026-11-08 WIB

Owner approved personal DM scope and a shared scope per group for todo, agenda
and active reminders. `john_agenda` mutations and task deadline reconciliation
now admit authenticated non-owner callers within their existing chat scope.
Trusted business handlers call native cron internally; restricted models still
have no generic cron or host tools. Delivery is derived from the authenticated
origin, never model-supplied. Native cron remains the sole scheduler. Existing
transport admission allowlists remain; this is not public signup/open DM access.

Production had uncommitted sharing/identity exceptions absent from the checkout.
Deployment used a reviewed narrow overlay to preserve unrelated logbook/finance
work, remove shared-DM expansion only from task/agenda access, and install the
repository's verified phone/LID identity resolution. No data migration/deletion
or replay of old reminders was performed. Existing items may be reconciled in
their own chat; an unchanged intentional cron pause is preserved. Future task
and agenda mutations reconcile normally in each profile. Other pre-existing
live logbook/finance policies are outside this change; repo policy is not proof
of identical live behavior for those features.

Default/owner profiles and the runtime code copy received the business overlay;
SOUL gained the multi-user policy without replacing other live instructions.
Private rollback copies are under runtime backups, prefix
`multiuser-20261108T123840Z`. `john-native` restarted successfully; WhatsApp health
reported connected with empty queue. Registry audit confirms John agenda/tasks
available without cronjob_manage, terminal or file/code tools in group profile.

Verification: npm test passed (303 Node tests, module self-tests, runner and 11
bridge tests). Final full native source-overlay run passed 142 tests, including
shared-group membership coverage. Live-overlay focused suite passed
23 agenda/job tests, including two DMs/two groups, foreign-ID denial, reschedule,
delete/restore, no-agent jobs and fixed origin delivery. No outbound WhatsApp
probe was sent; actual reminder reception remains unverified in this session.


## Subsequent deployment outage â€” 2026-11-08 20:30 WIB

A later deployment at approximately 20:25 WIB switched the live `code` symlink
to release `9b0f841368e4f52f86587a5265ccf8fdadd4181c` and replaced live John
plugins. That release lacked `native/scripts/desktop_runtime.py`, although the
existing systemd override still invokes it, causing exit status 2 and repeated
restarts. Restored only that launcher from this checkout, without rolling back
or replacing the later deployment. Service became active and WhatsApp connected;
pending inbound media was observed in startup logs. A future deployment must
include the launcher required by its existing unit override.

The later deployment superseded the earlier multi-user live overlay: its plugin
again contains owner agenda guards. Do not claim the earlier multi-user code is
still deployed, and reconcile the subsequent release's changes before restoring
multi-user functionality. The branch commit remains `bef1119`; this recovery did
not overwrite the later plugin/business work or databases.

Recovery verification: npm test passed; repeated health checks retained the same
PID/restart counter with WhatsApp connected. Actual reply receipt was not tested.


## Integrated main audit and startup recovery â€” 2026-11-08 WIB

Another main deployment activated `91d2821` at 20:39 WIB, again losing the
release-local desktop launcher. Persistent dependency-runtime override now calls
`launchers/desktop_runtime.py` outside the code symlink; current dependency Python
and release host_runtime remain. John recovered and WhatsApp connected, with
stable PID/restart count during subsequent verification. See
[native/MERGE_AUDIT.md](native/MERGE_AUDIT.md) for incident evidence and decisions.

Merged origin/main through `91d2821` into the working integration branch,
preserving native group tag/@all, finance/Sheets and whitelist behavior, concise
persona and retired legacy CI deployment. Retained generic verified phone/LID
identity, scoped multi-user agenda/todo, latency cooldown and desktop support.
Todo/agenda no longer use main's earlier cross-DM sharing exception, following
the user's explicit private-DM/shared-group decision. Other sharing behavior is
unchanged. Native provisioning now reflects already-live group vision/image
configuration while host tools remain owner-only.

Deployment preflight rejects missing/invalid runtime scripts before switching
live state. Stable launcher is installed and rolled back with unit/code/profile
state. Native tests use the invoking dependency interpreter; base root/python
was observed missing OpenAI. Deployment lock is closed on both success/failure.
Verification: npm test passed; merged native suite passed 155 tests; focused
launcher/preflight/rollback tests passed after the dependency-interpreter change.
Identity compatibility coverage now uses bidirectional transport fixtures and
asserts unverified pairs are denied. No real user/group message was sent.


Integration activation: merge `d08d0c0` was pushed to both main and the integration
branch, then deployed as a complete commit-addressed release using the corrected
deployer and dependency interpreter. Deployment reran all 155 native tests (pass)
and reported connected. Repeated checks retained the same PID with NRestarts=0.
The VPS working checkout had one local SOUL edit requiring direct image execution;
that policy is now retained in tracked source rather than left as a divergent
runtime-only change. No secrets, databases or untracked skills were staged.


## Follow-up outage prevention â€” 2026-11-08 WIB

Work continues directly on main, fast-forwarded to the integrated source. The
reason prior work used a branch was that the session started on that existing
branch; the integration and deployment were subsequently pushed to main.

Forensic chat/tool evidence shows the 20:25 and 20:39 incidents bypassed the
native deployer: ad-hoc Python changed code/plugins/SOUL/active-release.json,
then transient systemd units only restarted John. No health-check rollback
controller ran. See native/MERGE_AUDIT.md for the verified timeline.

New stable release_guard.py is installed alongside the desktop launcher and
runs as systemd ExecStartPre. It restores an incomplete manual release switch
to last-healthy-release.json, after validating fallback containment and files;
rejected SOUL files are backed up before restoring code/plugin links/policy.
Fallback metadata is updated only after three consecutive connected health
checks. Official deploy also probes shared upstream media/platform imports
before mutation and refuses to run within john-native.service's cgroup.
SOUL requires the official main/dependency-runtime deployment flow; no ad-hoc
copy/symlink/restart bypass. Database, vault, credentials and WA sessions are
outside recovery. A complete but semantically broken manually edited release
or arbitrary deletion remains outside static-file recovery; do not bypass the
official test/health transaction.

Verification: npm test passed; initial expanded native run passed 160 tests.
Fixtures cover manual-switch recovery, invalid/escaping fallback rejection,
consecutive health checks, failed activation rollback and deploy process scope.
Additional upstream-import-failure coverage was added before final activation.

Focused deploy regression suite subsequently passed all seven cases, including
upstream-import failure and refusal to mark a guard-restored previous release as
successful activation. Full deploy-time suite is rerun from the commit archive.


Activation verified: `1542f0b` was committed/pushed directly on main and deployed
through the official controller. Its commit-archive deployment passed all 162
native tests, then three consecutive connected health checks. systemd journal
confirmed the stable ExecStartPre guard validated that release, and the separate
last-healthy marker records the same SHA. Subsequent checks remained active with
NRestarts=0. The expanded recovery fixtures ran against isolated roots; no
intentional production outage or unsolicited WhatsApp message was introduced.


## Owner runtime delegation policy â€” 2026-11-08 WIB

Owner requested OpenCode delegation for the runtime/deployment work that caused
recent outages. SOUL and john-delegate-opencode v1.1.0 now make this mandatory
for owner-authorized John runtime/startup/update/deploy tasks, including small
patches. Routine secretary and image tasks remain direct. Native-host guidance
supersedes stale hybrid/operator directions. Worker failures are blockers; John
must not recreate the mutation manually. Delegation does not authorize deploy
when the owner's requested scope was code-only.

The supported worker is ~/.local/bin/opencode 1.19.3; ~/.opencode/bin/opencode
is a different 2.1.1 CLI, so PATH-based substitution is unsafe. A real no-tools
probe using 9router/ag/claude-sonnet-4-6 in a separate transient systemd user unit
exited 0 with OPENCODE_DEPLOY_WORKER_OK. The observed worker cgroup was outside
john-native.service. This proves worker connectivity/process separation, not
a real worker-authored production mutation or deploy. No keys were printed or
approval flags changed.

Official deployment now installs the tracked worker skill into the owner-only
skill store as a managed release link, backed up/restored together with plugins
on failure; provisioning also installs it. Missing worker skill fails preflight.
The deterministic startup guard, main integration, tests, import smoke, health
checks and rollback remain mandatory regardless of the worker model. Prompt
routing is agent policy, not a new OS privilege boundary. No group host access
or alternate deployment endpoint was added.

Verification before activation: skill-creator quick_validate passed for the
updated entrypoint; npm test passed and all 162 native tests passed in a staged
source overlay. Deployment tests verify installation and rollback of the owner
worker skill and preflight refusal when it is missing. The installed worker
procedure will be read through the native skill loader after activation.


Activation verified: `6283af2` was committed/pushed on main and installed via the
official external deployer; the commit-archive run passed all 162 native tests.
Native owner skill_view loaded v1.1.0 and its native-deployment reference from
the managed skill path. The loader emitted an outside-trusted-directory warning
for the owner profile path but returned the content; no trust/approval setting
was changed to suppress it. WhatsApp connected and NRestarts remained 0 during
checks. This verifies policy installation and external worker connectivity;
an actual future WhatsApp-triggered worker deployment was not exercised.


## Secretary list latency â€” 2026-11-08 WIB

User screenshot showed a three-minute, iteration-23 wait for todo/acara. Session
trace confirmed the scoped agenda tool had already succeeded at 23:09:04 WIB;
the agent continued with notes/session search, guessed databases, broad source
and backup discovery and raw unscoped SQL. Provider time contributed per call,
but the unnecessary tool loop after successful data retrieval caused the delay.
The service stayed active/connected with no auto-restarts. No private message
contents or personal records are copied into this context.

Native quick_lists.py now consumes exact short list queries after normal gateway
admission, reads only existing scoped Store/agenda APIs and renders WIB card/tree
text without model calls or subprocesses. Non-list/mutation queries fall through.
Combined requests return every requested section; consecutive short queries no
longer start a running model turn. Scoped one-hour/eight-snapshot mappings preserve
visual IDs only when replying to the exact bot list. Business-field media/file
injection is neutralized. DB errors get a short deterministic failure response.
SOUL/schema direct ordinary successful list requests to finalize immediately,
without host, history or optional-metadata discovery. No legacy # path restored.

User clarified OpenCode delegation policy applies to John/Hermes, not to this
Codex agent. This fix is implemented directly in Codex. A separate requested
inventory found no using-skill on VPS and no global OpenCode skill directory or
extra configured instruction/skill paths; Hermes/repo skill files alone are not
proof of automatic OpenCode discovery. No skill package installation was requested
or performed as part of that inventory.

Verification before activation: 169 native tests passed, including actual gateway
consumer calls that assert no agent turn, scope separation, combined queries,
future event filtering, read failures and exact quoted-list mappings. npm test
was also run; its completion is checked before the task commit.

Additional focused tests passed for ambiguous identical visible lists: conflicting
record-ID maps are not guessed. A copied-data handler probe on VPS completed
combined todo/acara rendering in 7.77 ms (server compute only, no WA delivery or
provider call). npm test completed successfully. Manifest declares the new
post_gateway_admission hook; deployment reruns the expanded native suite.


Activation verified: `3da8113` was pushed to main and deployed through the
official controller. Its commit-archive run passed 171 native tests; WhatsApp
health reported connected with NRestarts=0. Native plugin discovery confirmed
post_gateway_admission registered, and a real owner-profile hook invocation
handled combined todo/acara rendering in 51.16 ms without agent/provider calls.
This was an internal hook invocation with no outbound WhatsApp message, so it
measures server handling rather than end-to-end delivery latency. Live snapshots
are scoped and bounded; no private list contents were logged in this checkpoint.


## VPS OpenCode laptop-profile installation â€” 2026-11-08 WIB

Owner requested the VPS OpenCode setup match the laptop. Installed the union of
73 skills visible to the laptop OpenCode profile (local OpenCode/shared Gemini/
Agents roots), including using-skill and its ECC references, project-context,
auto-commit-github, Ponytail, Impeccable, Noslop and debugging/research guidance.
Global files live under ~/.config/opencode; Windows skill/user paths were
translated to Linux. Copied three custom agent files, 13 slash commands, global
AGENTS/CLI preferences, Caveman and anime-notifier plugin files and state.
Installed pinned Ponytail 4.9.0 outside the John repo, preserving the VPS plugin
API dependency. Existing provider credentials and service password were retained;
laptop credentials, machine-local Graphify MCP, node_modules and logs were not
transferred. Backups are private under ~/.config/opencode-profile-backups.

Default model now matches the laptop's Gemini Flash High through the existing
VPS 9router provider; custom agent model aliases were adapted to that provider.
Interactive PATH now selects ~/.local/bin/opencode 1.19.3 after NVM initialization;
the separate incompatible 2.1.1 executables were not removed. John worker calls
already pin the supported executable. Normal CLI loads the plugins; --pure worker
runs continue excluding external plugins while retaining global skills.

Verification: OpenCode debug discovery found all 73 expected skills (74 including
one builtin). A real pure/plan run successfully invoked the skill tool to load
using-skill and returned SKILL_ROUTER_OK. A separate normal run with both plugins
active returned PROFILE_PLUGINS_OK. Resolved config included the research/explorer
and three Cavecrew agents. Interactive opencode --version returned 1.19.3 after
correcting NVM's later PATH prepend. npm test passed; John remained active with
NRestarts=0. No gateway restart, public OpenCode listener or new permission bypass
was introduced. Skills requiring external CLIs/accounts still require their own
installed dependencies/authentication; copying a skill is not proof of those
integrations working. The Codex app's connected plugins are not migrated by this
filesystem profile installation.


## Drive hierarchy reconfiguration â€” 2026-11-10 WIB

Browser verified the owner moved existing files into John Mustard / Logbook /
Rafid and John Mustard / Keuangan. Existing spreadsheet IDs remain valid; the
Google drive.file credential cannot read metadata for the manually created
folders. Folder IDs stay in private runtime configuration, outside Git.

Native Sheets supports LOGBOOK_OWNER_FOLDER_ID and FINANCE_FOLDER_ID as direct
targets, retaining legacy fallback when unset. Manual finance sync reuses and
persists the scoped book spreadsheet ID; owner maintenance routes finance books
to monthly finance tabs instead of rewriting their first tab as an activity
logbook. DD/MM/YYYY dates now select their actual month. SQLite/evidence remain
authoritative. No Drive files are moved and existing file permissions stay intact.

Verification: npm test passed; eight focused Sheets tests passed, including
moved-file reuse without creating folders/files and correct finance month.
Reviewed call sites and scoped ID ownership. Production activation and live sync
are pending at this checkpoint. Creating new files in the manually created
folders may need Google Picker authorization under the existing drive.file scope.

Integrated concurrent finance category/manual-record changes from origin/main;
kept its category detection, nominal extraction, date parser and existing tests.


### DM folder clarification ï¿½ 2026-11-10 WIB

Owner clarified finance must use one subfolder per DM user, analogous to the
logbook hierarchy. FINANCE_OWNER_FOLDER_ID selects the owner's existing Rafid
folder. Other DM folders use the scoped chat ID; owner maintenance derives the
scope from each stored finance book, rather than putting all users in the owner's
folder. Existing group finance files stay separate at the finance root. Existing
spreadsheets are moved with verified parent updates and their IDs are preserved.
New finance spreadsheets retain inherited permissions, without enabling public
link sharing. Existing permissions are not changed.

Live Drive API successfully created the owner's finance subfolder under the
manually created Keuangan folder despite parent metadata being unavailable with
drive.file. New subfolder creation is therefore verified, not blocked by that
metadata limitation. No OAuth scope expansion is required.

DM finance backend credentials/folder configuration is installed in the restricted
profile as well as owner profile; existing WhatsApp admission and contact
whitelist guards still apply. No terminal/tool privileges or Google OAuth scopes
were expanded. Eleven focused Sheets tests and npm test passed after the DM
clarification. Final activation/live readback remains pending.


### Private email access and file links â€” 2026-11-10 WIB

Owner requested DM users supply an email for access to only their own finance
folder/files. john_logbook now offers link (returns the stored spreadsheet URL
without changing sharing) and share (explicit user-requested email, reader role,
verified Google permission, idempotent when already shared). Sharing rejects
group chats and owner-selected foreign finance books; the scoped active book
is authoritative and caller-provided record IDs cannot redirect the target.
Folder sharing covers its child files. Schema instructs John to share only when
the current DM user explicitly requests it and supplies the email. No real
recipient was supplied in this session, so no live email permission was granted.

Fourteen focused Sheets tests passed, including two-user folder separation,
foreign-ID sharing denial, group denial, link retrieval, idempotent reader
permissions, and absence of public-link creation. Final activation/readback
will be verified after required npm checks finish.


### Activation and live acceptance â€” 2026-11-10 WIB

Business code 89cbe32 was pushed to main and activated through the official
external deployer; 181 native tests passed and sustained WhatsApp health was
connected, with NRestarts=0. npm test passed after the final feature change.
VPS GitHub fetch could not authenticate, so the exact reviewed Git history was
transferred in a Git bundle and fast-forwarded without changing credentials.
Pre-existing untracked files were preserved on both workspaces.

Backed up business SQLite and existing spreadsheet grid data privately on VPS
before live sync. Live maintenance sync succeeded and readback matched all
written rows in three existing spreadsheet files: activity logbook first tab,
owner finance November and existing group finance November. Dirty state is 0.
Drive parent readback confirms activity under Logbook/Rafid, personal finance
under Keuangan/Rafid, and group finance remains at Keuangan root. Original
spreadsheet IDs are preserved; no duplicate spreadsheets were created.

Email-sharing behavior was tested with mocked Google responses and scoped
callers; no real email was supplied or shared. A future real user request is
still needed for actual email permission and WhatsApp delivery acceptance.
This documentation checkpoint does not require redeploying the unchanged code.


### Private Firecrawl crawler - 2026-11-10 WIB

Owner requested high-volume crawling on the existing Oracle 2-core / 12-GB ARM64
host through Coolify. Installed independent `firecrawl-private`, UUID
`a4xz5djllasxatkqqvbrkb0y`, with loopback-only API `127.0.0.1:3002`, no public
domain, persistent PostgreSQL/RabbitMQ/Redis volumes and one concurrent crawl
worker/browser page. See [native/FIRECRAWL.md](native/FIRECRAWL.md) and the
secret-free [Compose configuration](native/firecrawl.compose.yaml).

The existing Minecraft workload used approximately 5.7 GiB before installation.
Aggregate Firecrawl memory ceilings are 2912 MiB; API admission uses MAX_RAM=0.92
because the default shared-host memory threshold stalled the legacy queue worker.
Container CPU/memory ceilings remain enforced. After final tuning, readiness,
HTTP-200 scrape content and a three-page crawl with readable Markdown all passed;
API was healthy with zero restarts/OOM and approximately 1.3 GiB host memory
available. Large-crawl throughput and reboot recovery have not been benchmarked.
Repository `npm test` passed; existing unrelated untracked attachments preserved.

No Hermes runtime/provider changes were made. The required OpenCode no-tools
probe, unit `john-opencode-firecrawl-probe`, hit its 90-second runtime limit with
no response. Hermes provider activation and an actual Hermes tool-call test are
pending that worker becoming available; do not substitute manual runtime edits.
The native John service remained active/running during final checks.


## Simplified Sheets and original photo links - 2026-11-10 WIB

Owner requested one message-time column (WIB), original chat in Berita, private
photo URLs from a per-user files subfolder, and removal of start/end/location/
internal ID/status from Sheets. Finance keeps separate category/nominal columns.
Legacy finance Sheet1 migrates in-place to Ringkasan with the same clean format
as monthly tabs; stale rows/removed columns are cleared. Historical manual rows
used a placeholder vault_id and fabricated noon times: render no evidence link
or send time unless real transport provenance exists; recover original text
from the old Ref field without the synthetic Nominal prefix. No local records
are deleted. Original CSV IPB export remains separate.

Native inbound hook captures bounded authenticated message provenance before
rewrites; record/draft/update persist it with the business entry. Model fields
cannot overwrite it. Photo uploads are scoped through Vault containment and
Drive user folders, reuse stable evidence keys, retry partial uploads and verify
size/checksum; inherited permissions are retained, no public-link grant. SOUL,
tool schema, inbound hint and logbook skill document the revised rules for John.
Verification: 22 Sheets/format tests, seven legacy logbook tests and npm test
passed. Native activation/live readback remain pending. GitHub fetch currently
fails to connect; an unrelated outgoing crawler commit must not be published
as part of this task. Preserve all unrelated crawler work.


Final owner label clarification: the visible column is `chatlog`, not Berita.
Legacy SQLite/CSV field names remain unchanged. npm test and 22 focused format/
Sheets tests passed after this label change.

Earlier code 730daa3 was activated through the official deployer: 189 native tests
passed, WhatsApp health connected, NRestarts=0. Live sync readback matched all
five rendered tabs across three existing files; old Sheet1 became Ringkasan,
original IDs/parents were preserved and dirty state is 0. Real private Drive
photo upload passed checksum/size verification, repeated upload reused its ID,
and no anyone permission existed. The synthetic probe photo was trashed after
the check; the real per-user files folders remain. Both live SOUL profiles
contain the updated spreadsheet/folder policy. Final chatlog-label code
6086eaa was activated through the official deployer with connected health.
Live sync/readback then matched all five tabs, including chatlog headers;
dirty state is 0 and original file IDs/parents remain intact. Push main is withheld while unrelated outgoing
crawler work remains unpublished; no force push or history rewrite was used.

### Firecrawl HTTPS domain - 2026-11-10 WIB

Owner requested firecrawl.raftfeed.dev and continued Coolify management. Added
its DNS-only Cloudflare A record through the signed-in integrated browser.
The existing firecrawl-private service now stores the HTTPS domain and backend
port override 3002 in Coolify. Raw Compose declares the required Traefik Basic
Auth middleware using a private bcrypt users file under the proxy bind mount.
Credentials and hashes remain outside Git; localhost:3002 is still private.
No Hermes runtime/provider changes were made.

Verified public DNS resolution, a valid TLS certificate, HTTP-to-HTTPS redirect,
401 without credentials, authenticated readiness, and an authenticated scrape
with expected demo-catalog content. Firecrawl containers remained healthy.
The first npm test run passed all 303 Node tests but hit a local runner connection
reset; a complete retry passed, including runner and 11 bridge tests. Preserve
unrelated in-progress Sheets edits in this shared workspace. See native/FIRECRAWL.md
for access controls, private credential locations and digest-pinned update steps.


### Firecrawl Google login - 2026-11-10 WIB

Replaced public Basic Auth with Cloudflare Access Google-only instant login,
24-hour application sessions and the existing John owner only allow policy.
Access app fa4a79a8-cb0e-4940-8d5c-ce50ab4eaf81 protects the whole hostname.
Proxied CNAME now targets existing tunnel b5673773-1125-43ab-95ef-64a52d2fd303;
its new published route sends firecrawl.raftfeed.dev to localhost:3002.
Coolify still manages firecrawl-private but its API domain is cleared and raw
Compose disables Traefik exposure. No direct public-origin Firecrawl router
remains; old Basic Auth files are historical and not used for public login.

Verified saved Google provider/owner policy, anonymous HTTPS redirect to Access,
existing authenticated browser access to API without password prompt, direct
origin proxy fallback 503 plus absence of router labels, local readiness and
catalog scrape content after container recreation. npm test passed in this run.
Fresh manual Google credential entry and external programmatic Access service
auth were not tested/configured. Hermes runtime settings were not changed.
See native/FIRECRAWL.md for update invariants and current access architecture.


### Firecrawl workspace UI - 2026-11-10 WIB

Owner requested a cloud-like dashboard limited to self-hosted features. Added
native/firecrawl-ui: a dependency-free Node 22 workspace with Scrape, Crawl, Map,
Markdown/HTML text preview, JSON/Markdown export, cURL examples, persistent SQLite
activity, pagination and cancellation. Public playground was visually inspected;
cloud account dashboard required sign-in, so no pixel-perfect cloud parity claimed.
The separate surface uses warm white/orange with locally licensed DM Sans and
preserves John's own design system. See native/firecrawl-ui/DESIGN.md and README.md.

Coolify firecrawl-private now includes workspace image
local/firecrawl-workspace:20261110-4, localhost:3102, 384 MiB/0.25 CPU ceiling and
workspace-data volume. Cloudflare's existing protected hostname tunnel route now
targets localhost:3102; local engine stays at 3002. Existing supported /v2 routes
proxy to that engine; raw API jobs do not appear in workspace history. No John
runtime, WhatsApp tool permissions, auth-provider settings or npm dependencies
changed. The workspace's public network boundary remains Google owner-only Access.

Live browser checks passed: scrape with Markdown/HTML, completed three-page crawl,
next-page navigation, JSON download, cancel, zero-URL Map handling, restored request
options from activity, API examples, and desktop/mobile layouts without overflow.
Container recreation retained activity and results. Mock integration checks cover
origin/CSRF, validation, exports, cancellation, pagination host confinement and
restart persistence. Final npm test passed (305 Node tests, runner and 11 bridge
tests). Anonymous public / and /api/jobs redirect to Access; direct origin returns
proxy fallback 503; engine readiness passed and John remained active/NRestarts=0.

Limits: 500 pages/request, five active workspace jobs, 16 MiB engine response,
32 MiB result/job, 1 GiB soft storage stop and 200 recent activity rows. Large-volume
throughput remains unbenchmarked. Interrupted synchronous calls are not replayed;
known crawl IDs resume polling. Cancelled partial results are not collected. Map
may return no URLs without a discoverable sitemap/index. Screenshots/AI extraction,
Search, billing, Agent and Browser are omitted. Build a new local image before
changing its Coolify tag; retain the data volume and disabled public Traefik route.

## OpenAI model choices - 2026-11-11 WIB

Authenticated central 9Router catalog exposes 20 cx models. Laptop OpenCode raftfeedAI config now contains all 20, reload/discovery passed, other settings match the private backup, and cx/gpt-6.1-sol returned the expected marker (HTTP 200). npm test passed: 305 Node tests, module/runner checks and 11 bridge tests. See native/OPENAI_MODELS.md.

VPS OpenCode and both John profiles are requested but NOT yet verified complete. Native OpenCode worker session ses_e36d4d96dffeM5Sa9q4qkinyAs was resumed in unit john-opencode-openai-finish-20261111; inspect its private task result before retrying mutations. Last configuration readback before resume showed zero cx entries/aliases. SSH then stalled/timeouts, so worker effects and old-unit stop remain uncertain. Preserve defaults (live John Flash Medium), credentials, permissions and sessions. Six unrelated outgoing commits predate this task; do not publish them with this documentation change.


Follow-up verified readback: VPS OpenCode provider 9router now contains all 20 cx model entries. John default/owner still have zero model_aliases and both retain ag/gemini-3.8-flash-medium. Worker units john-opencode-openai-direct-20261111 and john-opencode-openai-aliases-20261111 exhausted their bounded runs without the required result JSON; the latter is inactive. John service remains active. Alias activation remains incomplete; do not claim OpenAI selection on John is configured. Earlier worker stop completed. Latest worker session: ses_e36c7e497ffe61CRRwnb07gt6I.


## OpenAI aliases completed and worker diagnosis - 2026-11-11 WIB

Supersedes incomplete alias checkpoints above. OpenCode build worker with cx/gpt-6.1-sol completed both profiles (unit john-opencode-openai-sol-20261111, session ses_e36a4eed4ffemLtMU3FCalgDCo). Independent readback verifies 20 cx aliases per profile, exact equality of all non-alias config with private backups, unchanged Flash Medium defaults and active John service. No restart or WA message. Result JSON is private runtime evidence. Flash High workers repeatedly explored profile/launcher source and were killed by systemd RuntimeMaxSec, not observed model network timeouts. Session database confirms agent build; research-agent misselection was ruled out. Sol completed the same bounded setter task; use explicit build agent and verified paths for future worker tasks. This comparison supports a model/task execution issue, not proof of a general OpenCode defect.

Final verification npm test passed again (exit 0), including Node suite, module/runner checks and 11 bridge tests. Push remains withheld because six unrelated outgoing commits predate this task.

## WhatsApp admission recovery - 2026-11-11 WIB

User reported silence in group mentions and DM. Service/bridge were active/connected but watch admission_conflict repeated. Separate OpenCode build worker cx/gpt-6.1-sol (unit john-opencode-wa-recover-20261111) found owner profile also enabled WhatsApp transport. Backed up owner config privately, set only owner.platforms.whatsapp.enabled true -> false using native setter; non-owner/default config retains sole transport. Worker comparison reported unrelated config unchanged. Restart completed at 07:06:10 UTC (14:06:10 WIB); independent readback verifies default enabled, owner disabled, 20 aliases each, connected queue0 and service active. Logs since restart contain no admission_conflict. Worker reached runtime limit before final result JSON, so source evidence is its journal and private backup. No outbound test message or history reset. Real incoming DM/group response remains unverified.

Repository npm test passed after recovery (exit 0, Node/module/runner checks and 11 bridge tests).

## Group quote author implementation - 2026-11-11 WIB

Live adapter already populates reply_to_author_id from bridge quotedParticipant, but John persona omitted it. persona.py now emits separate quoted_author status/name for group quotes using existing transport_aliases and bounded read-only contact lookup; no quote preferences/phone numbers or owner privilege. Current speaker display label is explicitly unverified. Eight persona tests passed before final privacy review; final checks pending. VPS worker stopped before implementation because its GitHub SSH credential cannot fetch configured repo; laptop GitHub push works. Implementation is local and activation pending. Preserve production's sole default WhatsApp transport and owner transport disabled.
Final implementation verification: nine persona/privacy regressions passed, full npm test passed (exit 0); diff/callers reviewed for quote/current sender separation and unchanged authority. Activation remains pending.

## Group quote author activation complete - 2026-11-11 WIB

Official deployer activated pushed release 9cd8c91eac2c39fb8989ffb66e29ffeafcf94817 via separate user unit john-opencode-group-sender-activation-20261111. Independent live readback confirms code release and both persona hashes b60f5c68d29583998d9069335a2bd3deb07f2f8bcdf818b8e0802a1bf348ff07 match tested source. Service active, NRestarts=0, bridge connected queue0. Worker verification confirms configs byte-unchanged, 20 aliases each, owner transport disabled, retained old-release file hash unchanged. Reported untracked file is outside active fixed Vault root and old release remains intact; no data moved/deleted. Native VPS suite 193 tests passed, nine persona regressions passed, full npm test passed locally. VPS npm run reached 305 passing Node tests but system Python lacked Flask; not a product failure or a full VPS npm pass. Real incoming group quote/current sender/mention acceptance remains untested; no outbound WA probe sent. Evidence JSON remains private under runtime tasks. Worker session ses_e365373e6ffebVAqYosMsdGeC7.


## Workflow interview - 2026-11-11 WIB

Agreed behavior is recorded in docs/plans/john-workflow-spec.md: responsive secretary alongside one persistent technical worker, serial queue, relevant message steering, automatic bounded approach/model changes, milestone/blocker/completion updates and queryable status. Interrupted work after restart must report and wait for owner resume, never auto-resume. Main concern is silent stalls. Interview authorizes specification only; no runtime changes implemented. Timing thresholds remain to be measured.

Specification review and git diff whitespace check passed; required npm test passed (exit 0). No runtime/configuration changes performed.

## Workflow correction and production activation - 2026-11-11 WIB

Correction63bc4022de307204ad92b64a6e25f83d507ca5cb imported/reviewed and npm test passed again locally; pushed main SHA independently verified. Worker final evidence:214 pinned native tests,21 workflow subset,305 Node plus module/runner/11 bridge checks passed. Corrected greedy OpenCode argv, selected existing intended GitHub identity, structured progress tracking and independent test/Git/fresh deployment verification (worker receipt is not completion authority). Official deploy unit john-workflow-activation-20261111 exited0 and activated63bc402; active/healthy ledgers match. Independent root readback: release63bc402, both installed workflow supervisor hashes689a551b6664e2c1a221953a7f72f084da51aa4386419f89564eed574849563c, bridge connected queue0, service active NRestarts0. Managed fallback/delegation endpoint drift reconciled, aliases20 preserved each, Medium retained, default transport true/owner false. No business/history reset or outbound WhatsApp message.

Activation evidence private/tasks/workflow-activation-20261111-result.json currently deployed_checks_pending; additional worker isolated smokes may still run in unit john-opencode-workflow-activate-20261111. Real incoming owner-DM responsiveness/serial technical job/notification receipt and ALL6 semantic acceptance still need user-driven messages. Do not claim fixture coverage proves actual WhatsApp receipt. Prior timeout handoff superseded for release/deployment state; preserve unknown unfinished jobs conservatively.

## Daily briefing test contamination repair — 2026-11-17 WIB

07:00 cron traceback captured a generated owner script containing the test caller
and scratch fixture DB, despite the real owner target in business settings.
Deployment ran native tests with HERMES_HOME pointing at the live primary home;
BriefingTestBase did not isolate get_hermes_home, so configure tests overwrote
managed briefing scripts (including the routed owner profile during native tests).
This was not evidence that the owner lacked authorization or secrets were absent.

Deployment now uses a disposable Hermes home for both test subprocesses; briefing
fixtures also bind their script home to their own temporary directory. Deployment
regressions reject any test home under the live profile (failed on old code).
No authorization or unknown-send replay guard is relaxed. npm test passed;
324 pinned native tests passed with the service dependency interpreter and Node PATH.
Inline diff/caller review and git diff --check passed. Initial native attempts used
an interpreter without ruamel and a system Node without SQLite; corrected tooling
passed the full suite, without installing dependencies.

John had regenerated the real owner script before the authorized 08:40 test;
cron finished ok and business receipts confirm both todo_sent and event_sent with
result sent. Phone receipt is not independently verified. Restored native cron and
business time setting to 07:00 WIB; next scheduled run is 18 November. Permanent
code activation is pending this checkpoint. Preserve private operational evidence
outside Git and unrelated .codex-remote-attachments.

Activation completed: release fbd3682 is pushed and active through the official
external deployer; its isolated 324-test gate passed again. Active/healthy ledgers
match, John active with NRestarts=0, WhatsApp connected queue zero. Real owner
digest script SHA-256 is identical before and after deployment, demonstrating the
previous overwrite no longer occurs. Schedule restored to 07:00 and both receipts
remain confirmed. No additional WhatsApp probe or replay was sent.

## Daily briefing prevention audit — 2026-11-17 WIB

Follow-up audited test/deploy entrypoints, scheduled script writers and native
self-update instructions. Found a remaining unsafe instruction explicitly running
native tests with the live HERMES_HOME, plus inherited environment in deployment
that could retain business DB paths, owner scope and provider credentials.

New native/scripts/test_runtime.py runs tests in a disposable profile/temp root
with OS-only inherited environment. Deployment uses the same environment/command
builders; manual native test instructions and managed self-update skill use the
runner and existing service dependency interpreter. This prevents ambient service
state from redirecting ordinary tests; it is not an OS sandbox against arbitrary
code that explicitly accesses absolute live paths. No scheduler, owner access,
unknown-send replay policy or business data migration changed.

Verification: npm test passed; 326 pinned native tests passed through the new runner.
Fresh-process regression starts with fake live profile/DB/API settings, creates a
same-name digest script, and verifies the fake production script and DB untouched.
Deployment regressions inject service settings and reject their inheritance: six
failures against prior deployer, ten tests pass after patch. Inline code/security
review and git diff --check passed. Activation pending this checkpoint.

Activation verified: df8dc1e pushed and active through official external deployment,
whose clean-environment 326-test gate passed again. Both release ledgers match;
John active/NRestarts=0, WhatsApp connected/queue0. Owner digest script checksum is
unchanged across deployment; installed owner self-update instructions match the
new release. Cron remains enabled at 07:00 WIB, next 18 November, last_status ok
and no last_error. No outbound probe or claim reset was performed. npm test passed
for this implementation; the final documentation checkpoint changes no behavior.

## Owner self-repair execution repair — 2026-11-17 WIB

Owner requested fixes to Hermes/John coding execution after the briefing repair
loop. Evidence: owner config allowed 20 tool iterations; default eight remains.
SOUL still mandated delegation for cross-module diagnosis despite owner no-subagent
preference. Earlier worker failed after five extra provider recovery cycles.
Terminal get_secret reads lacked the active task-local scope, and skill_manage
repeatedly failed patching a release-backed managed skill.

Owner managed settings now use 96 steps, disable delegation toolset and set
agent.auto_recovery_cycles=0 (ordinary retries/fallback remain). Native pinned
resolver test confirms effective 96; existing disabled toolsets are merged,
models and other settings preserved. Provisioning/deployment share these settings
and exact-byte rollback; operational drift recognizes owner execution policy.
Default/group configuration is unchanged. Pinned Hermes source is not modified.

New owner-DM-only john_runtime inspect bypasses shared Store mutation and reads
current profile config, source/checkout revisions, and literal AST digest bindings.
It opens the configured business DB read-only, never executes generated scripts,
accepts no paths/identity overrides, and reports secret presence/authorization
booleans rather than values. Source revision vs checkout HEAD is explicitly not
remote freshness or delivery proof. Denial tests cover non-owner/group/cron/forged
paths; fixture overwrite regression proves mismatched captured owner/DB detected
without creating a DB or delivery claims.

SOUL/self-update guidance now uses direct evidence, native coding planner,
reproduction, scoped tests/review and checkpoint-based continuation; a new turn
is not permanently blocked by a prior turn limit. Managed linked skill edits go
through versioned worktree source, not repeated skill_manage calls. Authorization,
unknown-effect reconciliation and official detached deployment remain mandatory.

npm test and 330 native tests passed with isolated runtime. Initial new-config
check caught an integer passed to native setter (expects strings); corrected
serialization and repeated full native suite passed. Inline security/caller review
and diff whitespace checks passed. Activation pending this checkpoint. These
changes improve execution conditions; they do not prove model reasoning parity
with another coding agent or actual incoming WhatsApp coding acceptance.

Activation completed: e9c765c pushed and active through official detached deploy;
330-test gate passed again. Active/healthy ledgers match; John active/NRestarts=0,
WhatsApp connected/queue0. Private pre/post config comparison: default profile
byte-identical; owner semantic differences are only agent.max_turns,
agent.auto_recovery_cycles and agent.disabled_toolsets. Main/delegation models,
approval settings, aliases, transports and all other config preserved.
Installed owner-scoped john_runtime probe returned source e9c765c, effective native
96 budget, zero recovery ladder, delegation disabled and all real briefing script
bindings true. No delivery executed. Installed SOUL/self-update skill hashes match
the tested release. This is an operator scope smoke, not actual incoming WhatsApp
coding acceptance or proof of model reasoning parity. Final context-only checkpoint
uses the already-passed implementation checks; unrelated attachments untouched.

## Natural reminder presentation — 2026-11-17 WIB

Owner screenshot shows native Cronjob Response/internal ID/English management
footer around a valid scheduled reminder. Pinned Hermes already supports
cron.wrap_response=false, so use that setting for both profiles rather than
rewriting content or patching upstream. Official deployment applies it through
the native setter with private config backups; provisioning sets the same default.
Rollback now restores backups in reverse order so multiple edits to owner config
restore its exact original bytes (existing deployment regressions caught this).
No schedules, recipients, original reminder body or delivery claims are changed.

Native rendering regression exercises _deliver_result with actual profile config,
spies on redacted delivery content and prevents all sends; both profiles produce
exactly the reminder body with no wrapper. 331 native tests passed. npm test first
hit the existing migration test's randomly selected Fetch-forbidden port; full
retry passed. Existing rollback tests initially failed on duplicate config backup
ordering and pass after reverse restoration. Inline diff/caller review and
whitespace checks passed. Activation pending this checkpoint; no WA test sent.

Activation verified: c2a2a81 pushed and active through official external deployment;
331 native tests passed again. Both active/healthy ledgers match and WhatsApp is
connected with queue zero. Independent semantic comparison confirms both profiles
changed only cron.wrap_response to false, preserving other cron and all unrelated
settings. No test reminder, schedule mutation or receipt reset was performed.
Actual next scheduled phone receipt remains unverified; native rendering is tested.
