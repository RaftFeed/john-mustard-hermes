# Spesifikasi workflow John

Tanggal: 2026-11-11 Asia/Jakarta. Spesifikasi disetujui owner; alur sudah diimplementasikan.
Aktivasi release 63bc402 tercatat 2026-11-11. Kontrak dan acceptance yang masih
pending: [native/WORKFLOW.md](../native/WORKFLOW.md). Bagian rencana berikut historis.

## Tujuan
John melayani sekretaris harian dan pekerjaan teknis secara seimbang. Masalah utama yang ingin dicegah: diam/macet tanpa kabar sehingga owner harus berulang kali meminta lanjut.

## Keputusan pengguna
- Chat, tugas dan pengingat tetap dilayani saat pekerjaan teknis berjalan di belakang.
- Pesan baru tidak otomatis membatalkan pekerjaan aktif. Pesan relevan menjadi arahan untuk pekerjaan tersebut; ambiguitas penting diklarifikasi, bukan ditebak sebagai pembatalan.
- Maksimal satu pekerjaan teknis aktif; pekerjaan teknis berikutnya antre secara persisten. Tidak menjalankan worker teknis paralel demi kesederhanaan dan beban VPS.
- Untuk pekerjaan yang sudah diminta, John menyelesaikan implementasi, verifikasi, commit, push dan deployment yang relevan tanpa konfirmasi rutin. Tanyakan hanya keputusan penting atau risiko data. Scope/izin awal tetap mengikat.
- Model dipilih otomatis sesuai tugas. Kegagalan berulang atau penelusuran tanpa kemajuan memicu perubahan pendekatan/model tanpa meminta persetujuan rutin.
- Kabar hanya ketika tahap penting berubah, ada hambatan atau selesai; status dapat ditanyakan kapan saja. Hindari progres berkala tanpa informasi baru.
- Setelah restart John/VPS yang memutus pekerjaan: periksa efek yang sudah terjadi, laporkan status terakhir, tandai menunggu lanjut dan tunggu instruksi owner. Jangan otomatis melanjutkan mutasi. Tugas antre juga tidak boleh melewati pekerjaan terputus sampai diputuskan lanjut/batal.

## Alur yang diperlukan
1. Terima permintaan, tentukan hasil dan batasnya; buat ID pekerjaan dan status persisten.
2. Pisahkan eksekusi teknis dari pelayanan chat; satu worker teknis aktif, sekretaris tetap tersedia.
3. Simpan tahap, bukti kemajuan, sesi/unit worker, hasil tes, SHA lokal/remote, serta status deploy/delivery sesuai pekerjaan. Jangan simpan credential atau isi chat pribadi dalam log publik.
4. Hubungkan arahan/status baru ke pekerjaan yang tepat; bila ada beberapa target yang mungkin, klarifikasi singkat.
5. Deteksi worker mati, batas waktu dan pengulangan tanpa bukti baru. Rekonsiliasi efek sebelum retry; jangan membuat penulis ganda atau mengulang mutasi yang belum pasti.
6. Coba pendekatan/model alternatif secara terbatas. Jika tidak bisa maju, kirim hambatan konkret beserta langkah yang dibutuhkan, bukan diam atau terus menelusuri.
7. Selesai hanya setelah hasil yang diminta terverifikasi. Bedakan tersimpan, pengingat aktif, push berhasil, deploy sehat dan pesan diterima.

## Batas dan pilihan implementasi
- Pertahankan satu transport WhatsApp, satu penulis bisnis dan satu scheduler; owner DM/grup tetap terisolasi.
- Pertahankan database/Vault, alias model dan sesi; tidak ada reset history untuk memperbaiki pekerjaan macet.
- Reuse fasilitas pekerjaan/sesi/recovery Hermes dan modul John yang ada sebelum membuat penyimpanan atau scheduler baru.
- Core Node tetap tanpa dependency npm tambahan. Perubahan runtime/deploy melalui worker terpisah dan deployer resmi dengan health/rollback.
- Satu acuan konfigurasi operasional untuk model/fallback/worker/transport; instruksi persona tidak boleh berisi fakta runtime yang bertentangan. Pertahankan nilai produksi yang terverifikasi sampai ada keputusan menggantinya.
- Ini spesifikasi perilaku, bukan izin mengaktifkan semua kemampuan Hermes atau memperluas akses pengguna lain.

## Kriteria penerimaan
- Saat worker teknis sengaja ditahan, DM baru dapat membaca/mengubah tugas melalui tool normal tanpa menunggu worker; pengingat tetap berjalan.
- Dua permintaan teknis menghasilkan satu worker aktif dan satu antre; status keduanya bisa ditanya.
- Arahan baru untuk pekerjaan aktif tercatat dan digunakan tanpa meluncurkan worker penulis kedua.
- Worker timeout/mati terdeteksi dan menghasilkan status/kabar hambatan; tidak perlu pesan lanjut hanya untuk mengetahui kegagalan.
- Pengulangan pencarian tanpa informasi baru memicu tindakan alternatif terbatas atau laporan hambatan, bukan loop tanpa akhir.
- Restart pada tahap sesudah commit/push/deploy merekonsiliasi efek dan memberi laporan menunggu lanjut; tidak mengulangi aksi atau melanjutkan otomatis.
- Kabar tahap penting tidak terkirim berulang untuk transisi yang sama setelah retry/restart. Pemulihan koneksi tidak boleh membuat notifikasi beruntun.
- Klaim commit/push/deploy dibuktikan SHA dan kesehatan; tugas/pengingat dibuktikan hasil tool; penerimaan pesan nyata dibedakan dari health connected.
- Tes owner DM, non-owner DM, mention/reply grup, kutipan dan scope data tetap lulus; lakukan acceptance WhatsApp nyata yang diotorisasi sebelum mengklaim alur penuh teruji.

## Asumsi dan keputusan teknis terbuka
- Arahan pekerjaan teknis dan notifikasinya tetap di owner DM; izin grup tidak diperluas.
- Batas waktu respons chat, ambang stagnasi, jumlah perpindahan model dan lama antre akan ditetapkan dari baseline terukur; angka belum disepakati, jangan mengarang SLA.
- Pilihan model bukan otomatis mengikuti label High; evaluasi keberhasilan tugas dan kemajuan nyata. Flash Medium aktif dan mismatch Low pada source harus direkonsiliasi tanpa diam-diam mengganti default.
- Telusuri penyimpanan jobs Hermes/John yang aktif, cara mengirim status ke origin, dan perilaku recovery sebelum menentukan perubahan kode.

## Status
Interview cukup untuk memulai desain implementasi berbasis inspeksi. Dokumen ini tidak mengotorisasi implementasi atau deployment; tunggu permintaan pengguna untuk mengerjakannya.
