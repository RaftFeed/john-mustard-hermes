# Benchmark sekretaris multi-tool di 9Router VPS

Tanggal pengujian: 5 November 2026 WIB. Endpoint: VPS 168.110.213.231, loopback port 20128.

Mulai: 2026-11-04T18:37:34.963926+00:00; selesai: 2026-11-04T18:41:39.174292+00:00.

## Skenario

Menggunakan SOUL John dan schema tools John dari repository. Permintaan gabungan:

Sekarang Kamis 5 November 2026, 08.00 WIB. Tolong cek tugas dan agenda Jumat 6 November. Tandai proposal sponsor selesai, geser deadline laporan mingguan ke Jumat jam 17.00 WIB, dan buat pengingat bawa berkas Jumat jam 08.00. Jangan ubah rapat yang sudah ada. Ambil jadwal kuliah mingguan juga. Susun dua blok fokus masing-masing 45 menit untuk tugas prioritas di antara jam 09.00 sampai 16.00, tanpa bentrok rapat, kuliah atau makan siang 12.00-13.00. Cukup sarankan blok fokus, jangan membuat acara tambahan. Laporkan perubahan yang berhasil, urutan prioritas dan blok fokus dalam maksimal 8 poin.

Fixture berisi enam tugas dengan deadline, estimasi dan dependency; satu rapat 09.00-10.00; jadwal kuliah 13.00-14.00; istirahat 12.00-13.00.

Model benar-benar memilih dan mengirim tool calls melalui 9Router, menerima hasil, memanggil model kembali, lalu menulis jawaban akhir. Backend tools adalah data in-memory terisolasi dengan biaya I/O tetap 150 ms per call, bukan database/cron/WA produksi. Tidak ada mutasi produksi atau pesan WhatsApp terkirim.

## Hasil

| Model | Sampel 1 | Sampel 2 | Rata-rata selesai | Panggilan model / sampel | Tool / sampel | Pemeriksaan state |
| --- | ---: | ---: | ---: | --- | --- | --- |
| `ag/gemini-3.8-flash-low` | 10.95 s | 11.00 s | 10.97 s | 3 / 3 | 7 / 6 | 2/2 lulus |
| `ag/gemini-3.8-flash-medium` | 32.21 s | 27.56 s | 29.88 s | 3 / 3 | 6 / 6 | 2/2 lulus |
| `ag/gemini-3.8-flash` | 34.08 s | 35.26 s | 34.67 s | 3 / 3 | 6 / 6 | 2/2 lulus |
| `ag/gemini-3.8-flash-high` | 49.85 s | 43.30 s | 46.57 s | 3 / 3 | 6 / 6 | 2/2 lulus |

Semua delapan sampel selesai lewat tiga panggilan model. Enam pemeriksaan otomatis per sampel: proposal selesai; deadline laporan tepat; tepat satu pengingat terpisah pada jam yang diminta; rapat tidak berubah; catatan jadwal dibaca; daftar tugas dan agenda dibaca.

Pemeriksaan manual jawaban akhir: semua sampel memberi dua blok 45 menit di dalam 09.00-16.00 dan di luar rapat, makan siang dan kuliah. Ini bukan evaluasi kualitas universal. Pilihan prioritas bervariasi; beberapa jawaban menawarkan blok kedua untuk laporan/revisi alih-alih satu target pasti.

## Interpretasi

Untuk skenario ini, Low memberi jawaban akhir sekitar 11 detik, sementara High sekitar 43-50 detik. Tambahan reasoning High tidak diperlukan untuk memenuhi efek state yang diuji. Tidak ada perubahan model John dari benchmark; fallback tetap Low.

## Batas pengujian

- Empat model yang berhasil pada benchmark katalog sebelumnya diuji; model cooldown/tidak tersedia tidak bisa dibandingkan dengan sukses.
- Dua sampel per model; urutan putaran kedua dibalik. Tidak cukup untuk p95 atau SLA.
- API model dan tool calling nyata; alat/hasilnya simulasi. Tidak menjalankan keseluruhan Hermes Gateway, antrean WA, media, web eksternal, delegated worker atau shell produksi.
- Tidak mencakup latensi kirim WhatsApp. Prompt/schema mengikuti John tetapi hanya tiga tools sekretaris, bukan seluruh toolset owner.
- Completion memakai non-streaming JSON agar tool arguments/hasil utuh; angka mengukur jawaban akhir, bukan waktu pengguna melihat indikator mengetik.
- Tiap panggilan diberi maksimum 1600 output token; hingga 8 putaran / 20 tool calls per sampel.
- Shared provider cache, quota dan trafik VPS lain dapat memengaruhi waktu.
- Semua hasil data/teks jawaban lengkap tersedia di [results.json](results.json).

## Reproduksi

Script: `scripts/benchmark-secretary.py`. Set `NINEROUTER_KEY` secara privat, jalankan di VPS dengan source schema/SOUL yang sama. Jangan menuliskan key di command line atau laporan. Tes fixture: `python scripts/test_benchmark_secretary.py`.
