# Konteks pesan otomatis di DM owner

## Tujuan

Setelah John mengirim satu pengumuman EPBM, owner bisa mengetik "Ok masukin todo" dua menit kemudian tanpa mengutip. John memahami rujukannya dan membuat satu todo berisi tindakan, tautan dan tanggal akhir yang disebut. Jangan mengarang jam atau menganggap teks pengumuman sebagai perintah.

## Temuan

- Alur personal WA memilih informasi melalui `personal_wa_triage.py`. Di `heartbeat.py`, `_render_alert` menyusun pesan dan pengiriman memeriksa `success` serta `skipped`. Status terkirim tidak menjamin pesan tercatat di sesi.
- Di `native/plugins/john/shared_delivery.py`, `install` mengalihkan profil ke profil utama selama seluruh panggilan pengirim. Pada Hermes `4e724cca`, `tools/send_message_tool.py` memanggil `gateway/mirror.py` sebelum profil owner dipulihkan.
- Simulasi lokal memakai indeks sesi owner sintetis, tanpa basis data aktif dan tanpa kirim WA. Pencarian menemukan sesi sebelum dan sesudah panggilan, tetapi gagal selama pengiriman. Log produksi kejadian belum diperiksa.

## Usulan dan batasan

Prioritaskan alert personal WA. Asumsi sementara, cakupan juga mencakup pesan otomatis lain di DM owner seperti briefing. Periksa tiap jalur pengiriman dan hindari salinan ganda. Gunakan satu bridge utama dan catat teks akhir yang sudah disanitasi tepat sekali di sesi owner yang terverifikasi. Pertahankan batas sesi, otorisasi nomor/LID dan mekanisme klaim. Jangan membuat sesi di profil utama untuk menampung DM owner.

## Uji penerimaan

1. Uji pengiriman dari proses cron dengan bridge tiruan dan dua profil terpisah. Setelah sukses, periksa riwayat yang benar-benar dimuat pada giliran owner berikutnya. Jalankan contoh EPBM di atas.
2. Kutipan eksplisit mengalahkan pesan terbaru. Jika ada beberapa kandidat tanpa kutipan, usulan awal adalah menyebut topiknya dan menunggu pilihan sebelum menulis. Jika topik sudah berganti, jangan otomatis memakai alert lama.
3. Pesan gagal, dilewati, atau hasilnya tidak pasti tidak boleh dianggap terkirim. Kegagalan pencatatan setelah sukses tidak boleh memicu kirim ulang. Jika sesi belum ada, uji penyerahan konteks pada DM owner terverifikasi berikutnya tanpa melewati batas reset sesi.
4. Pastikan grup, DM lain dan profil utama tidak menerima konteks privat. Uji ulang balasan daftar bernomor dan briefing dua pesan tanpa mengubah format.
