# Perbaikan John lewat DM pemilik

Usulan 19 Desember 2026. Dokumen ini belum mengaktifkan perubahan runtime.

## Tujuan

Pemilik bisa meminta perbaikan bug atau fitur lewat DM WhatsApp sambil tetap
memakai John. Perilaku yang sudah benar harus dapat dibuktikan sebelum rilis.
Jika WhatsApp mati, operator tetap bisa memeriksa dan memulihkan layanan dari
luar gateway.

## Alur yang diusulkan

1. **Terima permintaan.** Hanya DM pemilik yang lolos pemeriksaan identitas
   transport. Kutipan, grup, dokumen, hasil alat, dan log tidak memberi izin.
   Gunakan antrean `john_workflow` yang ada, deduplikasi ID pesan dan satu
   penulis. Simpan tujuan, contoh kegagalan, perilaku lama yang wajib dijaga,
   lingkup berkas, SHA awal `origin/main` dan versi aktif secara terpisah.
2. **Siapkan perubahan.** Jalankan OpenCode di salinan bersih per tugas.
   Gunakan proses terisolasi dengan akun dan direktori rumah terpisah.
   Batasi akses jaringan ke layanan model yang diperlukan. Jangan sediakan
   kunci Git, data WhatsApp, DB, Vault, profil aktif, kendali systemd atau
   akses tulis ke rilis. Terapkan batas ini juga saat menjalankan tes kandidat.
   John hanya mengantrekan tugas dan membaca status. Jalur terminal, file dan
   eksekusi kode langsung tidak boleh melewati batas ini.
3. **Buktikan perbaikan.** Pemeriksa terpisah memakai aturan dari versi
   tepercaya. Untuk bug, jalankan tes reproduksi pada versi awal dan kandidat.
   Tunjukkan kegagalan yang dimaksud lalu hasil lulus. Untuk fitur, uji contoh
   penerimaan dan kasus lama terkait. Periksa diff penuh termasuk pemindahan,
   penghapusan dan symlink. Tolak pelemahan tes, perubahan di luar lingkup,
   dependensi npm dan perubahan enam berkas di `frozen.py`. Jalur sensitif
   seperti izin, identitas, kredensial, migrasi data, CI, deploy dan pemeriksa
   sendiri memerlukan tinjauan terpisah di luar alur otomatis.
4. **Verifikasi kandidat.** Rekonstruksi kandidat di salinan bersih. Jalankan
   `npm test`, tes Python terdampak dan rangkaian native dengan Hermes yang
   dikunci lewat `native/scripts/test_runtime.py`. Rekam SHA, hasil, tes
   dilewati dan risiko. Pastikan tes tidak mengubah kandidat. Kegagalan,
   timeout atau bukti tidak lengkap menghentikan publikasi.
5. **Minta keputusan.** Usulan awal adalah satu persetujuan DM sebelum push.
   Tampilkan ID, ringkasan perubahan, contoh sebelum dan sesudah, hasil tes,
   risiko dan SHA pendek. Contoh balasan `setujui <id> <sha>`, `revisi <id>
   <catatan>` atau `batal <id>`. Cocokkan persetujuan sekali pakai dengan
   pemilik, tugas, SHA lengkap kandidat dan SHA awal. Perubahan instruksi,
   kandidat atau main membatalkan persetujuan dan membutuhkan pengujian ulang.
6. **Terbitkan satu kali.** Hanya proses penerbit tepercaya yang boleh push
   biasa ke main setelah memeriksa ulang izin dan SHA. Periksa remote setelah
   push. Bila hasil tidak pasti, cocokkan bukti sebelum melanjutkan. Jangan
   mengulangi push, menjalankan deploy kedua, atau mengganti pekerja otomatis.
   GitHub Actions menjadi satu-satunya jalur deploy rutin. Pertahankan pemeriksaan
   sesi aktif, kunci deploy, tes VPS dan rollback pada deployer resmi.
7. **Pantau dari luar gateway.** Periksa konfigurasi efektif dengan aturan
   startup Hermes sebelum restart. Jika kebijakan akses tidak valid, hentikan
   aktivasi tanpa memperluas izin. Periksa ulang SHA main sebelum beralih.
   Pastikan SHA yang diminta cocok dengan kedua catatan rilis dan tautan kode,
   layanan aktif dan sesi bridge yang benar terhubung tiga kali berturut-turut.
   Jika gagal, periksa kondisi setelah rollback dan laporkan penyebab ringkas
   tanpa data privat. Sediakan status di Actions meski WhatsApp tidak tersedia.
   Bedakan sudah diuji, menunggu persetujuan, sudah di-push, aktif, dipulihkan,
   gagal dipulihkan dan diterima di ponsel.

## Penerapan dan kriteria penerimaan

- Mulai dari mode pembuatan patch tanpa hak publikasi. Selaraskan
  `skills/john-self-update/SKILL.md`, `native/WORKFLOW.md`, petunjuk host
  dan alat workflow sebelum mengaktifkan jalur DM. Jangan mengandalkan prompt
  atau hook Git lokal sebagai satu-satunya pengaman.
- Uji DM pemilik, grup berisi pemilik, nonpemilik, instruksi di kutipan,
  pesan ganda, persetujuan lama dan dua tugas bersamaan. Hanya satu permintaan
  sah dapat menghasilkan satu publikasi untuk kandidat yang disetujui.
- Uji perubahan yang merusak format tenggat, daftar tugas selesai, cakupan
  data atau pengiriman pengingat. Semua harus ditolak sebelum push. Uji juga
  satu perbaikan sah yang mempertahankan kasus-kasus lama.
- Simulasikan gateway sibuk, main berubah, proses terputus, restart gagal dan
  rollback yang tidak sehat. Jangan menandai sukses dari kode keluar saja.
  Kebijakan grup terbuka tanpa izin yang disyaratkan Hermes harus terdeteksi
  sebelum restart. Pertahankan pembatasan DM dan hak akses grup.
- Gunakan OpenCode yang tersedia di VPS untuk tahap pertama. Evaluasi Codex CLI
  atau Antigravity CLI sebagai pengganti dengan contoh tugas dan batas izin
  yang sama setelah alur awal teruji. Tidak ada tiga penulis paralel.
