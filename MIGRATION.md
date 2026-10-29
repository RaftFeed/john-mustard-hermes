# John Mustard ke Hermes

## Tujuan

Hermes akan mengambil alih agent loop agar capabilities bisa diperluas. Tools,
personality, data ownership, dan perilaku WhatsApp John tetap menjadi kontrak.
Tahap 1 menyiapkan repo terpisah dan baseline. Implementasi berikutnya menyediakan
pilot Hermes untuk teks. Status sekarang: Hermes menjadi runtime tunggal untuk teks
dan media; lihat AGENTIC.md dan hermes_bridge/README.md. Bagian baseline di bawah
mencatat tahap migrasi terdahulu.

Repo sumber: https://github.com/RaftFeed/john-mustard
Repo tujuan: https://github.com/RaftFeed/john-mustard-hermes (private).
Branch migrasi: `codex/hermes-migration`.

History sampai commit dalam `migration/baseline.json` dipertahankan. Perubahan
lokal yang belum di-commit di repo sumber tidak disalin. File baseline mencatat
SHA-256 modul kontrak, deklarasi tools dari source, dan nama skills. Daftar itu
adalah inventaris statis, bukan hasil discovery Hermes atau bukti kompatibilitas.

## Arsitektur yang dituju

```text
WAHA -> parser/otorisasi -> commands (#)
                       -> queue FIFO/debounce -> adapter engine -> Hermes
                                                                   |
                                                        tools John via MCP
                                                                   |
                                                    SQLite / runner / WAHA
```

Core John tetap Node.js built-ins tanpa dependency npm baru. Hermes berjalan
sebagai service terpisah. Database John tetap menjadi sumber data tugas,
reminder, vault, kontak, dan preferensi. Penyimpanan sesi Hermes dipisahkan.
Scheduler John tetap satu-satunya pengirim reminder selama migrasi.

## Kontrak yang wajib dipertahankan

| Area | Perilaku yang harus tetap sama |
| --- | --- |
| Commands | Dispatch lokal di `src/commands.js`; jangan masukkan semua pesan `#` ke reasoning loop. Delegasi eksplisit `#vps`/`#hermes` yang sudah ada tetap dibatasi owner. |
| Queue | Debounce 1 detik, FIFO per chat, dan mailbox steering. |
| Tools | Pertahankan implementasi dan semantik argumen/hasil; jangan gantikan dengan tools bawaan bernama serupa. |
| Identitas | Pisahkan chatId, sender, owner, DM/grup, dan izin akses data di sisi server. |
| Personality | `config/system-prompt.md` lebih dahulu, lalu `system-prompt.md`; preferensi komunikasi dan active speaker tetap diteruskan. |
| Output | Formatter WhatsApp, larangan kebocoran reasoning, dan verifikasi mutasi sebelum konfirmasi. |
| Data | SQLite WAL, prepared statements, migrasi aman tanpa rename/drop tabel lama. |
| Provider | Rotasi/failover 429/503 tidak boleh hilang saat berpindah engine. |
| Runner | Sandbox tetap terpisah dan validasi SSRF tetap berlaku. |
| Skills | Frontmatter markdown dan sinkronisasi dua arah tetap dipertahankan sampai jalur penggantinya terbukti setara. |

## Temuan dari baseline dan penanganannya

- `src/extensions/hermes.js` saat ini adalah delegasi administrasi VPS dengan
  prompt server-management. Jangan gunakan fungsi itu langsung sebagai engine
  percakapan John.
- MCP sebelumnya mengisi `chatId: OWNER_PHONE`. Sekarang eksekusi membutuhkan
  bearer per turn yang memanggil closure milik handler chat; identitas tidak
  diambil dari argumen model. Tidak ada fallback owner untuk request eksternal.
- Konversi schema MCP sekarang rekursif untuk nested object/array. Tes HTTP lokal
  lulus; kecocokan SDK Hermes nyata masih perlu diuji.
- Target self-update sekarang checkout `john-mustard-hermes`, dengan branch dari
  `SELF_UPDATE_BRANCH`. Compose/contoh env memilih `codex/hermes-migration`.
  Default fungsi pembuat prompt tetap `main` untuk kompatibilitas kontrak tes lama.
  Eksekusi self-update/deploy dinonaktifkan secara default, dan script host memeriksa
  remote serta branch sebelum bekerja.
- Dua berkas prompt harus dibandingkan sebelum menyusun `SOUL.md`; jangan
  menganggap menyalin satu prompt mempertahankan semua konteks runtime.

## Status implementasi

- Source Hermes dipin ke `4e724ccad491be155fb7cbb8e64eaaee059bf80d`, Python 3.14.
  API programatik AIAgent dan konfigurasi MCP diperiksa dari source upstream.
- Compose project, nama container, port host, dan default target deploy dipisahkan.
  Data/volume tetap relatif terhadap checkout baru; credentials produksi tidak disalin.
- MCP memakai bearer sementara, antrean serial per turn, binding sesi SSE, dan
  revokasi setelah selesai. Provider callback memakai bearer yang sama dan tetap
  melewati cascade serta rotasi key John.
- Hermes menggunakan worker Python terpisah per turn untuk teks dan media.
  Preprocessing persona, tool guardrails, dan final formatter tetap milik John. Snapshot nomor item dibekukan agar beberapa mutasi tidak bergeser target.
- Persona dikirim dari prompt John yang sudah digabung dengan konteks dinamis.
  Tidak dibuat salinan SOUL.md kedua yang bisa berbeda dari prompt aktif.
- Audio dan media dibaca lewat analyzeAttachment dalam sesi Hermes yang sama.
  Tidak ada perpindahan otomatis ke engine legacy setelah Hermes gagal.

## Pekerjaan tersisa sebelum cutover

1. Build dan smoke-test container dari source yang dipin. Docker daemon lokal
   belum tersedia. Runtime Python 3.14.8 dan Hermes sudah berhasil dipasang
   terisolasi di `.runtime/` (diabaikan Git).
2. Smoke test AIAgent sesungguhnya sudah lulus pada Windows: discovery MCP,
   callback model via SSE, satu `addTodo` ke SQLite uji, dan respons akhir.
   Model masih berupa tiruan; lanjutkan ke provider dan akun WhatsApp pengujian.
3. Bandingkan skenario sapaan, candaan grup, preferensi panggilan, tambah/ubah/hapus
   tugas, reminder, media, tool error, timeout, dan burst chat pada data terisolasi.

Cutover membutuhkan hasil uji yang setara, satu jalur pengiriman WhatsApp aktif,
dan rollback engine tanpa mengubah database tugas. Jangan jalankan shadow mode
yang mengeksekusi mutasi atau mengirim pesan dua kali.

## Verifikasi

Jalankan `npm test` dari checkout baru. Seluruh tes lama harus tetap lulus.
Tes integrasi HTTP dan smoke test AIAgent nyata tersedia. Persona parity dari
model sesungguhnya dan akun WhatsApp belum diuji. Lihat `hermes_bridge/README.md`.

Hasil baseline 21 Oktober 2026 pada checkout baru: `npm test` exit 0;
151 tes Node lulus, 0 gagal, seluruh self-test modul dan runner Python lulus.
Repo sumber sebelumnya menjalankan 154 tes karena menyertakan tiga tes gateway
lokal yang belum di-commit. Tes itu tetap berada di repo sumber, tidak dihapus
atau dilemahkan untuk migrasi ini.

Verifikasi implementasi lanjutan: 160 tes Node, seluruh self-test modul dan runner
Python, serta 4 tes bridge Python lulus. `docker compose --env-file .env.example
--profile hermes config --quiet` dan pemeriksaan sintaks Bash lulus. Native smoke
test: dua callback provider dan tepat satu mutasi terverifikasi, tanpa akun WhatsApp.

Referensi resmi:
- https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp
- https://hermes-agent.nousresearch.com/docs/user-guide/configuration
