# Otonomi John dan delegasi coding

## Keputusan owner

- John boleh memulai dari DM asli owner, gangguan yang dikonfirmasi heartbeat,
  atau usulan fitur refleksi internal. Grup, pesan terusan, isi dokumen dan
  keluaran worker tidak memberi hak operator.
- Buka seluruh isi repo untuk pekerjaan otomatis kecuali enam berkas
  `FROZEN_PATTERNS`. Larang penulisan, penghapusan dan pemindahan berkas
  tersebut. Pertahankan metadata Git di bawah kendali supervisor.
- John mengelola layanan dan konfigurasi melalui akun layanan dan operasi
  admin terbatas. Simpan acuan frozen di luar akun John, di bawah root.
  John tidak memperoleh shell root.
- Codex dan Antigravity memakai panduan coding John yang sama. John menilai
  hasil akhir secara independen meski loop judge sudah lulus.
- Repo John boleh terbit otomatis ke main dan melewati deploy resmi.
  Repo VPS lain tetap lokal sampai ada permintaan push yang terpisah.

## Kriteria penerimaan

1. Satu penulis per repo. Deduplikasi insiden dan usulan fitur, batas revisi,
   lalu berhenti bila habis. Jangan mengeksekusi teks mentah dari masukan luar.
2. Skill delegasi dan panduan dibaca dari rilis yang sama untuk kedua CLI.
   Worker tidak memegang otoritas penerbitan.
3. Tes independen dan audit model chat John memakai diff aktual, bukti tes,
   arahan serta hasil judge bila ada. Audit gagal memicu revisi. Audit hilang,
   respons rusak, bukti berubah, atau efek belum pasti menghentikan penerbitan.
4. Perubahan pada enam berkas harus gagal di sandbox dan gate. Uji salinan
   acuan root, penolakan symlink dan penolakan operasi layanan di luar daftar.
5. Verifikasi tes lokal, SHA main, hasil Actions dan status pemasangan kebijakan
   host secara terpisah. Catat keterbatasan akses produksi.
