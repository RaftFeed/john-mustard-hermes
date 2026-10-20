# John Mustard ke Hermes

## Tujuan dan batas tahap 1

Hermes akan mengambil alih agent loop agar capabilities bisa diperluas. Tools,
personality, data ownership, dan perilaku WhatsApp John tetap menjadi kontrak.
Tahap 1 menyiapkan repo terpisah dan baseline; belum mengaktifkan engine Hermes.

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

## Temuan sebelum tahap 2

- `src/extensions/hermes.js` saat ini adalah delegasi administrasi VPS dengan
  prompt server-management. Jangan gunakan fungsi itu langsung sebagai engine
  percakapan John.
- MCP di `src/server.js` mengisi `chatId: OWNER_PHONE` saat tools/call. Ini belum
  cukup untuk multi-user. Identitas harus berasal dari konteks yang terautentikasi,
  bukan argumen yang dipilih LLM.
- MCP mengonversi schema tool secara parsial. Periksa tipe nested/array dan
  kecocokan transport menggunakan klien Hermes nyata sebelum mengaktifkan mutasi.
- `buildSelfUpdatePrompt` masih menunjuk `/home/ubuntu/john-mustard` dan menyuruh
  push ke `main`. Jangan jalankan `#selfupdate` atau `#deploy` dari lingkungan
  migrasi sebelum target repo, branch, dan deploy script dipisahkan.
- Dua berkas prompt harus dibandingkan sebelum menyusun `SOUL.md`; jangan
  menganggap menyalin satu prompt mempertahankan semua konteks runtime.

## Urutan implementasi berikutnya

1. Pin versi/commit Hermes yang benar-benar dipakai dan catat API serta konfigurasi
   dari instalasi itu. Dokumentasi online bukan pengganti verifikasi runtime.
2. Pisahkan target self-update/deploy, container, port, volume, credentials, dan
   database pengujian. Jangan sambungkan bot percobaan ke akun WhatsApp produksi.
3. Perbaiki konteks identitas MCP dan schema; uji owner/non-owner serta dua grup
   berbeda sebelum menyalakan tools mutasi.
4. Tambahkan adapter percakapan khusus dan pilihan engine eksplisit dengan legacy
   sebagai default. Jangan retry otomatis ke engine lain setelah timeout mutasi:
   aksi mungkin sudah berjalan.
5. Susun persona Hermes dari prompt aktif John dan pertahankan konteks dinamis.
6. Bandingkan skenario sapaan, candaan grup, preferensi panggilan, tambah/ubah/hapus
   tugas, reminder, media, tool error, timeout, dan burst chat pada data terisolasi.

Cutover membutuhkan hasil uji yang setara, satu jalur pengiriman WhatsApp aktif,
dan rollback engine tanpa mengubah database tugas. Jangan jalankan shadow mode
yang mengeksekusi mutasi atau mengirim pesan dua kali.

## Verifikasi

Jalankan `npm test` dari checkout baru. Seluruh tes lama harus tetap lulus.
Tahap 1 belum membuktikan koneksi Hermes, persona parity, atau MCP interoperability.

Hasil baseline 21 Oktober 2026 pada checkout baru: `npm test` exit 0;
151 tes Node lulus, 0 gagal, seluruh self-test modul dan runner Python lulus.
Repo sumber sebelumnya menjalankan 154 tes karena menyertakan tiga tes gateway
lokal yang belum di-commit. Tes itu tetap berada di repo sumber, tidak dihapus
atau dilemahkan untuk migrasi ini.

Referensi resmi:
- https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp
- https://hermes-agent.nousresearch.com/docs/user-guide/configuration
