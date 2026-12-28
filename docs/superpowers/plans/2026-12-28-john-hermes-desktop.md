# John lewat Hermes Desktop

> **For agentic workers:** kerjakan per tugas dengan `superpowers:executing-plans`. Status: disetujui owner 2026-12-28, termasuk dua keputusan di bawah.

**Tujuan:** Owner bisa ngobrol dengan John yang sama dari Hermes Desktop di Windows, dengan kuasa setara DM WhatsApp. WhatsApp tetap jalan seperti sekarang.

**Arsitektur:** Layanan kedua di VPS (`hermes serve`, profil `owner`) hanya mendengar di alamat Tailscale dan wajib login. Plugin John mengenali owner dari identitas login yang dibuat server. Gateway WhatsApp tidak diubah.

## Fakta dari Hermes `4e724cca` (diuji di server percobaan, 2026-12-28)

- Sesi Desktop mengisi `HERMES_SESSION_SOURCE`, tetapi `HERMES_SESSION_PLATFORM`, chat, dan user kosong. Karena itu `resolve_caller` menolak alat John, dan `owner_present` menolak laptop serta permintaan izin.
- Celah yang harus ditutup: `owner_context` di profil `owner` menganggap platform kosong sebagai sah. Alat host yang tidak butuh izin akan jalan di sesi Desktop.
- Server mengisi `HERMES_BROWSER_CONTROL_PRINCIPAL` dari identitas login (`tui_gateway/server.py`, `_set_session_context`). Klien tidak bisa memilih nilainya. Ini penanda owner yang dipakai, tanpa mengubah kode Hermes.
- Jendela kedua untuk sesi yang sama memakai `FanoutTransport`, yang tidak membawa identitas login. Penandanya bisa kosong.
- Desktop mendaftarkan `register_gateway_notify` dan menjawab `approval.respond`, jalur yang juga dipakai `_ask_owner`. Kemungkinan besar tidak perlu jalur izin baru.
- Penjadwal cron di `hermes serve` hanya menyala kalau `HERMES_DESKTOP=1`. Layanan kita membuang variabel itu, jadi hanya gateway yang menjalankan cron.
- Klien memilih sendiri label `SOURCE` (`whatsapp` dan `tui` juga diterima). Karena itu semua sesi di proses `serve` dianggap sesi Desktop, apa pun labelnya.
- **Koreksi dari uji langsung:** satu jendela aplikasi membuka beberapa sambungan, jadi penandanya bisa kosong walau jendelanya satu. `keep_login_on_shared_chats` mempertahankan penanda hanya kalau semua sambungan memakai login yang sama. Login campuran atau tanpa login tetap ditolak. Butir 2 di bawah berlaku untuk login yang berbeda.
- **Koreksi kedua:** saat menyambung ulang ke chat lama, aplikasi tidak menyebut sumbernya dan Hermes mengisi `tui`, jadi John menolak owner. `label_chats_desktop` mengubah nilai bawaan itu menjadi `desktop` khusus di proses ini. Label `tui` yang disebut eksplisit tetap ditolak.
- Sesi Desktop tidak punya ID pesan. `request_id` membuat gantinya untuk delegasi coding dan logbook.
- Percakapan yang terbuka tetap tercatat aktif. Giliran yang berjalan dikenali dari `desktop/interrupted_turns.json`.
- Login Desktop juga membuka terminal (`/api/pty`), berkas `.env` (`/api/env`), dan config. Semua itu **tidak melewati pagar izin John**.

## Batasan

- Hanya alamat Tailscale. Tidak ada `0.0.0.0`, Cloudflare, atau port publik.
- Kata sandi diisi owner sendiri, disimpan sebagai hash di luar repo publik ini. Alamat VPS juga tidak ditulis di repo.
- Grup, orang lain, cron, dan pekerja coding tidak mendapat hak baru.
- `native/host/PERSONALITY.md` dan format daftar serta pengingat tidak berubah. Tes yang ada tidak dilonggarkan.
- Tanpa dependensi baru dan tanpa menambal kode Hermes.

## Yang paling mungkin salah

1. Penanda kosong, salah, atau dari akun lain: ditolak, termasuk alat host.
2. Sesi dibuka di dua jendela: ditolak dengan pesan jelas, bukan dianggap owner.
3. Sesi WhatsApp grup dibuka dari Desktop: tidak boleh mencampur isi grup dengan hak owner.
4. Dua proses menjalankan cron: pengingat tidak boleh terkirim dua kali.
5. Desktop yang dibiarkan terbuka: tidak boleh menahan deploy selamanya (`ensure_idle`).

## Tugas 1: Uji coba tertutup

Tujuannya membuktikan fakta di atas sebelum kode John diubah.

- [x] Pemasang Windows resmi: `https://hermes-assets.nousresearch.com/releases/win32/stable/stable.appinstaller`, ditautkan dari `hermesagent.com/desktop` (tujuan `hermes-agent.nousresearch.com`). Penerbit Nous Research Inc., versi `v1.1.2`, butuh Windows 11 22H2.
- [x] Cocok: aplikasi `v1.1.2` meminta kontrak backend 8, dan server `4e724cca` juga 8. Yang tidak ada di server lama hanya fitur sampingan, terutama lampiran audio dan video (`media.attach`).
- [x] Jalankan `serve` sementara di VPS dengan `HERMES_HOME` percobaan, data palsu, dan alamat loopback. Jangan pakai data John.
- [x] `PLATFORM` selalu kosong, `SOURCE` `desktop`. `PRINCIPAL` sama untuk satu jendela, sambung ulang, dan sesi lama setelah restart; kosong untuk dua jendela; berbeda untuk akun lain. Tanpa login, koneksi ditolak (403).
- [x] RAM: 190 MB saat mulai, 270 sampai 390 MB setelah dipakai. Tersedia sekitar 3 GB.

**Lulus bila:** penanda stabil setelah sambung ulang dan restart, dan kosong tanpa login. Kalau tidak, rencana ini direvisi sebelum lanjut.

## Tugas 2: Identitas owner

**Berkas:** `native/plugins/john/identity.py`, `tools.py`, `workflow_tool.py`, dan `native/tests/test_identity.py` (diperluas, tidak perlu berkas baru).

**Antarmuka:** `desktop_owner(read_session, principal: str, configured_owner_ids: str) -> Caller | None`, dipanggil di awal `resolve_caller`. Nilai `principal` dibaca dari `JOHN_DESKTOP_PRINCIPAL`.

- [x] Tulis tes yang gagal: penanda cocok menghasilkan `owner=True` dengan alias yang sama seperti DM WhatsApp dan `chat_id` DM owner, supaya pengingat tetap terkirim ke WhatsApp.
- [x] Tulis tes penolakan: penanda kosong, beda satu karakter, `JOHN_DESKTOP_PRINCIPAL` kosong, sumber bukan `desktop`, platform terisi, dan sesi cron.
- [x] Implementasikan dengan `hmac.compare_digest`. Semua tes identitas WhatsApp tetap lulus tanpa diubah.

## Tugas 3: Pagar izin

**Berkas:** `native/plugins/john/permission_gate.py`, `native/tests/test_permission_gate.py`.

- [x] Tes: sumber `desktop` tanpa penanda yang cocok diblokir untuk semua alat host. Ini menutup celah platform kosong. Cron dan pekerja yang sah tetap berjalan.
- [x] Tes: owner Desktop yang menghapus data ditanya di aplikasi. `ya` berlaku untuk satu aksi, sedangkan `batal` dan waktu habis berarti ditolak.
- [x] Tes: pilihan "selalu izinkan" dan mode YOLO di Desktop tidak melewati pagar John.
- [x] Tes: perintah `laptop` boleh dari owner Desktop dan tetap ditolak dari cron dan grup.
- [x] Ubah teks yang menyebut "DM" supaya juga benar di Desktop.

## Tugas 4: Prompt untuk Desktop

**Berkas:** `native/host/OWNER_SOUL.md` dan tes prompt yang ada.

- [x] Tambahkan aturan singkat: Desktop yang sudah login setara DM owner, kepribadian sama, dan format khusus WhatsApp hanya dipakai di WhatsApp.
- [x] Pastikan `test_owner_soul_preserves_exact_personality_body` tetap lulus.

## Tugas 5: Layanan di VPS

**Berkas:** `native/host/john-desktop.service` (baru), `native/scripts/desktop_service.py` (baru: pemeriksaan alamat, daftar alat, login), `native/scripts/host_runtime.py`, `native/scripts/deploy_host.py`, dan tesnya. `provision_host.py` tidak berubah karena tidak memasang unit apa pun.

- [x] Unit menjalankan `serve --isolated` untuk profil `owner` lewat `host_runtime.py`, dengan alamat Tailscale, batas RAM, dan `Restart=on-failure`. Kegagalannya tidak boleh menjatuhkan `john-native`.
- [x] Berkas env terpisah di luar repo, mode 0600: username, hash kata sandi, dan secret sesi. Owner mengisi kata sandinya sendiri.
- [x] Deploy menghentikan layanan ini sebelum John diganti dan menyalakannya setelah rilis sehat. Rollback juga mengembalikannya.
- [x] Tes: Desktop yang terhubung tetapi diam tidak menahan deploy, sedangkan giliran yang sedang berjalan menahan.
- [ ] Firewall: port hanya bisa dijangkau dari laptop owner lewat Tailscale. **Menunggu izin owner.** Tanpa aturan ini, perangkat Tailscale lain milik owner tetap berhadapan dengan halaman login.

## Tugas 6: Rilis dan pembuktian

Langkah sesudah rilis butuh owner: kata sandi, pemasangan aplikasi, dan uji langsung.

- [x] Suite penuh di VPS dan `npm test` lulus, pemindaian rahasia bersih, commit, push, dan rilis sehat.
- [x] Owner memasang aplikasi, memilih **Connect to existing Hermes**, lalu login.
- [x] Jalankan `desktop_service.py --trust`, yang menghitung penanda akun owner dengan fungsi server lalu mengisi `JOHN_DESKTOP_PRINCIPAL`. Sebelum diisi, semua sesi Desktop harus ditolak.
- [x] Uji dari Desktop: lihat daftar tugas, tambah tugas lalu cek di WhatsApp, cek laptop, dan satu aksi berizin dengan `ya` lalu `batal`.
- [x] Uji sebaliknya: alamat publik VPS tidak menjawab port ini, login salah ditolak, dan grup WhatsApp tetap tanpa akses.
- [ ] Pantau satu hari: satu pengingat hanya terkirim sekali, dan RAM stabil.
- [x] Perbarui `FEATURES.md` dan `PROJECT_CONTEXT.md` (tetap paling banyak 250 baris).

## Cara mematikan

`systemctl --user disable --now john-desktop` memutus Desktop tanpa menyentuh WhatsApp. Mengosongkan `JOHN_DESKTOP_PRINCIPAL` mencabut hak owner di chat, tetapi terminal dan config masih bisa dibuka oleh yang punya login. Untuk memutus semuanya, matikan layanannya.

## Keputusan owner

1. **Terminal dan config di Desktop.** Usulan: terima, karena hanya kamu yang login lewat Tailscale. Akibatnya, siapa pun yang memegang loginmu bisa menjalankan perintah di VPS tanpa pertanyaan izin.
2. **Riwayat.** Usulan: chat Desktop dan WhatsApp menjadi percakapan terpisah, dengan tugas, catatan, dan memori yang sama. Menyatukan percakapannya berisiko karena dua proses menulis ke sesi yang sama.
