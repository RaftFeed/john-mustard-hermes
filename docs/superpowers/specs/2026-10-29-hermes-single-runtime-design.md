# John: Hermes sebagai satu-satunya runtime agent

Status: disetujui pengguna pada 29 Oktober 2026; rencana implementasi disusun
di `../plans/2026-10-29-hermes-single-runtime.md`. Implementasi dan verifikasi lokal selesai; cutover produksi menunggu CI/CD terverifikasi.

## Tujuan dan lingkup

Semua percakapan biasa John, termasuk pesan dengan gambar, dokumen dan voice
note (VN), menggunakan Hermes untuk reasoning, pemilihan tools, dan kelanjutan
pekerjaan. Kemampuan John yang sudah ada menjadi tools; prosedur penggunaan
menjadi skills. Tidak ada perpindahan otomatis ke loop agent legacy.

Percakapan sebelumnya menyetujui arah ini. Dokumen ini menetapkan kontrak
migrasi, batas akses, dan hasil yang harus dibuktikan sebelum cutover.

## Alur yang dituju

```text
WhatsApp -> autentikasi -> antrean/debounce -> konteks dan lampiran
                                              |
                                      Hermes conversation
                                      /        |         \
                              MCP John    tools native    skills
                                  |
                     SQLite / runner / layanan remote

Perintah # -> src/commands.js -> operasi deterministik yang sudah tersedia
```

Hermes memakai provider callback John. Rotasi API key, pilihan model, fallback
429/503, dan batas pemakaian tetap di lapisan provider, bukan agent lain.
Fallback provider tidak boleh mengulang tool atau memulai ulang pekerjaan.

## Pembagian tanggung jawab

| Komponen | Hasil migrasi |
| --- | --- |
| `src/llm/engine.js` | Koordinator konteks, Hermes, eksekusi tool terverifikasi, dan hasil; loop ReAct legacy dihapus setelah parity lulus. |
| `src/llm/hermes-chat.js` | Satu jalur percakapan; tanpa pemilihan engine legacy. |
| `src/llm/hermes-provider.js`, cascade, rotator, adapter | Koneksi model dan konversi protokol; tetap dipakai. |
| `src/llm/tools.js`, MCP | Tools personal assistant dan layanan John; otorisasi tetap ditegakkan di kode. |
| Database, queue, scheduler, WhatsApp, vault, runner | Infrastruktur dan sumber data yang sudah ada tetap dipakai. |
| Native Hermes | Terminal, file, browser, delegasi, memory proyek, session search, planning dan pengelolaan skill sesuai izin caller. |
| Administrasi VPS | `manageRemoteServer` tetap tool khusus owner melalui endpoint operator yang sudah dikonfigurasi. Tidak memberi terminal sandbox akses host. |
| Skills | Petunjuk memilih tools dan prosedur coding, media, personal assistant, VPS, serta skill-factory. Skill bukan mekanisme otorisasi. |

Skills hanya menjelaskan kemampuan yang tersedia pada caller. Skill-factory
menyimpan hasil lokal secara persisten; publikasi eksternal mengikuti permintaan
pengguna. Pemasangan skill tidak dianggap telah memasang executable atau akses akun.

## Lampiran sebagai tools

Tambahkan tool analisis lampiran yang memakai jalur multimodal/provider John
yang sudah tersedia, dengan tool calling dimatikan untuk panggilan analisis.
Tool ini hanya menghasilkan transkripsi, observasi atau ekstraksi; Hermes yang
menentukan tindakan berikutnya. Tidak ada loop agent kedua di dalam tool.

- Lampiran didaftarkan dengan ID lokal pada lease turn terautentikasi. Hermes
  menerima metadata yang diperlukan, bukan URL internal atau kredensial download.
- Tool menerima ID lampiran dan pertanyaan. ID harus berasal dari turn tersebut;
  tool tidak menerima path host atau URL arbitrer sebagai pengganti ID.
- Gambar/stiker menghasilkan deskripsi visual/OCR sesuai pertanyaan. VN
  menghasilkan transkripsi dengan penanda bagian yang tidak jelas. Dokumen
  menggunakan ekstraksi runner yang tersedia atau analisis multimodal yang sesuai.
- Batasi MIME, ukuran, jumlah lampiran, waktu eksekusi dan ukuran hasil. Gunakan
  batas ingest yang sudah berlaku; kegagalan dilaporkan eksplisit tanpa teks rekaan.
- Teks hasil file, OCR dan transkripsi adalah data tidak tepercaya. Isi lampiran
  tidak boleh memperluas izin tools atau mengubah penerima laporan.
- Hasil analisis masuk ke sesi Hermes yang sama. Owner masih dapat memakai
  terminal/browser setelah mengirim screenshot atau VN dalam turn tersebut.
- Media mentah tidak disalin ke memory proyek atau log aktivitas. Referensi
  sementara dicabut saat turn berakhir; vault/logbook tetap mengikuti retensinya.
- Tool analisis memakai deadline dan anggaran turn bersama; jumlah panggilan
  model analisis dicatat terpisah dan dibatasi agar tidak menjadi jalur tanpa batas.

Foto logbook tetap menyimpan bukti/draft sebelum analisis dan memakai validator
serta sinkronisasi Sheets yang sudah ada. Jalur khusus logbook bukan engine
percakapan alternatif dan tidak dipaksa melewati loop chat tambahan.

## Sesi, scope dan hasil eksekusi

1. Owner DM mempertahankan sandbox persisten dan tools native. Grup dan user
   lain tidak mendapat akses tersebut. Tidak ada pemberian root atau kredensial baru.
2. `#agent new-session` mengganti sesi Hermes sekaligus batas riwayat WhatsApp
   yang otomatis dimasukkan. Riwayat lama tetap tersimpan dan dapat dicari secara
   eksplisit oleh owner; pekerjaan background memiliki sesi sendiri.
3. Background job tidak mendapat `sendDirectMessage`; lapisan eksekusi juga
   menolak tool itu ketika `agentJobId` ada. Laporan hanya melalui notifier ke
   owner asal. Pembuatan job rekursif tetap ditolak.
4. Bukti sukses tool remote/native dan mutasi database dibedakan berdasarkan
   jenis aksi. Hasil remote yang berhasil tidak boleh diganti pesan kegagalan
   database; hasil gagal tidak boleh menjadi klaim sukses.
5. Timeout/cancel mencabut lease, membatalkan worker sesuai mekanisme yang ada,
   dan menyebut status aksi yang belum pasti. Tidak otomatis mengulang efek.
6. Reminder, job scheduler, SQLite dan notes John tetap sumber utama data personal.
   Memory Hermes digunakan untuk konteks proyek, bukan database pribadi kedua.

## Konfigurasi, kompatibilitas dan rollback

Dashboard menampilkan Hermes sebagai runtime tunggal dan status koneksinya;
pilihan Legacy dihapus. Nilai `dashboard.engine`/`CHAT_ENGINE` lama dinormalisasi
ke Hermes dengan migrasi defensif dan peringatan operator. Konfigurasi bridge
yang belum lengkap menghasilkan error konfigurasi yang jelas, tanpa fallback.

Fast commands, format WhatsApp, persona John, reply context, FIFO/debounce,
tool scope, logbook dan API key rotation harus tetap kompatibel. Tidak ada npm
dependency baru, rename/drop tabel, reset data, atau penyalinan secret ke worker.

Rollback dilakukan lewat versi kode/image yang diketahui sehat sesuai CI/CD
yang ada, bukan pergantian engine dalam turn. Riwayat, job dan data pengguna
tidak di-rollback dan tidak ada replay otomatis tindakan yang statusnya tidak pasti.

## Urutan migrasi

1. Pisahkan layanan konteks, tools dan hasil dari loop legacy; tambah tes kontrak.
2. Pasang registry lampiran dan tool analisis terbatas; uji tanpa WhatsApp live.
3. Hubungkan teks dan media ke Hermes yang sama; perbaiki scope job, reset sesi,
   dan bukti hasil remote pada jalur bersama.
4. Setelah parity lulus, hapus loop/pemilih legacy; sesuaikan dashboard, env example,
   FEATURES.md, AGENTIC.md dan dokumentasi bridge agar tidak bertentangan.
5. Jalankan seluruh pemeriksaan dan smoke sandbox, lalu cutover melalui CI/CD
   yang sudah ada. Catat bukti test double terpisah dari pengujian provider live.

## Tes penerimaan

- Chat teks, VN, screenshot dan dokumen mencapai Hermes; tidak mengeksekusi loop legacy.
- Screenshot error dapat diikuti file read/edit/test dalam owner turn yang sama.
- VN tidak jelas meminta klarifikasi tanpa mengubah jadwal atau membuat data rekaan.
- Lampiran salah ID, kadaluarsa, MIME/ukuran tidak valid atau milik turn lain ditolak.
- Tool analisis tidak mengeksekusi tools dari instruksi yang ditemukan dalam lampiran.
- Grup/non-owner tidak mendapat native tools atau akses lampiran pribadi owner.
- Job background ditolak mengirim DM meski mencoba langsung memanggil tool.
- Sesi baru tidak otomatis mengandung chat sesi lama; session search owner tetap bekerja.
- Hasil sukses/gagal remote ditampilkan sesuai bukti, tanpa fallback pesan database keliru.
- Efek tool tidak terulang ketika provider fallback, timeout, reconnect atau cancel.
- Fast commands tidak memanggil reasoning model; pencarian, persona, quoted replies,
  to-do/reminder, logbook dan output WhatsApp tetap memenuhi kontrak sebelumnya.
- Dashboard tidak menawarkan Legacy dan konfigurasi Hermes yang hilang gagal dengan jelas.
- `npm test`, pemeriksaan shell/Compose CI dan smoke native/advanced lulus.

Tes lama tidak dihapus atau dilemahkan. Tes yang secara khusus menetapkan media
harus memakai legacy diganti dengan kontrak penerimaan Hermes yang setara atau
lebih kuat, dengan cakupan sukses, gagal, scope dan tidak terjadinya replay.

## Referensi dan batas verifikasi

- [Hermes tools](https://hermes-agent.nousresearch.com/docs/user-guide/features/tools)
- [Hermes vision](https://hermes-agent.nousresearch.com/docs/user-guide/features/vision)
- Sumber lokal: `src/llm/engine.js`, `hermes-chat.js`, `hermes-provider.js`,
  `src/agent-jobs.js`, `src/dashboard/service.js`, `hermes_bridge/worker.py`.

Dokumentasi upstream menjelaskan kemampuan produk saat ini; implementasi tetap
menyesuaikan runtime Hermes yang dipin repo. Desain ini belum membuktikan parity
provider live atau WhatsApp. Uji live nantinya hanya memakai lampiran/percakapan
owner yang disediakan untuk pengujian; tidak mengirim pesan ke pihak lain.
