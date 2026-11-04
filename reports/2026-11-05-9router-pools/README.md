# Benchmark pool chat 9Router - 5 November 2026 WIB

Semua 30 ID dari katalog `/v1/models` diuji melalui endpoint autentikasi lokal VPS.
Empat ID berhasil, 26 tidak tersedia saat pengujian. Tidak ada perubahan konfigurasi John.

## Metode

- Prompt identik: Jawab dalam bahasa Indonesia, tepat satu kalimat singkat: apa manfaat membuat daftar tugas harian?
- Streaming, maksimum 256 output token, tanpa tools, concurrency 2, deadline baca 25 detik.
- Semua ID diuji sekali. Hanya yang berhasil diuji lagi: total 34 request.
- TTFT dihitung sampai teks jawaban pertama, bukan header/role/reasoning token.
- Waktu selesai mencakup keseluruhan request. Angka gagal adalah waktu penolakan, bukan kecepatan model.
- Routing akun memakai pool normal 9Router; tidak memaksa atau menonaktifkan akun.
- Inventaris koneksi aktif: dua akun OAuth Antigravity. Identitas/email/credential tidak disertakan.
- Dua sampel tidak cukup untuk p95, reliabilitas jangka panjang atau penilaian kualitas.
- Prompt sama memungkinkan cache provider; trafik lain di VPS dapat memengaruhi latensi.
- Ini request pendek, bukan sesi WhatsApp besar dengan banyak tools.

## Model yang menjawab

| Model | TTFT rata-rata | Selesai rata-rata | Selesai sampel 1 / 2 |
| --- | ---: | ---: | --- |
| `ag/gemini-3.8-flash-low` | 2.53 s | 2.56 s | 3.22 s / 1.90 s |
| `ag/gemini-3.8-flash` | 5.40 s | 5.43 s | 4.89 s / 5.97 s |
| `ag/gemini-3.8-flash-medium` | 5.75 s | 5.79 s | 6.29 s / 5.30 s |
| `ag/gemini-3.8-flash-high` | 5.84 s | 5.86 s | 5.55 s / 6.17 s |

Keempat ID melaporkan upstream model `gemini-3.8-flash-n`; suffix low/medium/high adalah varian routing/effort, bukan bukti empat model dasar berbeda.

## Seluruh katalog

| ID | Status saat diuji | HTTP | Waktu request pertama |
| --- | --- | ---: | ---: |
| `ag/claude-opus-4-6-thinking` | Cooldown / quota blocked | 503 | 0.017 s |
| `ag/claude-opus-5-5` | Cooldown / quota blocked | 503 | 0.025 s |
| `ag/claude-opus-5-5-high` | Cooldown / quota blocked | 503 | 0.022 s |
| `ag/claude-opus-5-5-low` | Cooldown / quota blocked | 503 | 0.028 s |
| `ag/claude-opus-5-5-medium` | Cooldown / quota blocked | 503 | 0.024 s |
| `ag/claude-sonnet-4-6` | Cooldown / quota blocked | 503 | 0.018 s |
| `ag/claude-sonnet-5-5` | Cooldown / quota blocked | 503 | 0.016 s |
| `ag/claude-sonnet-5-5-high` | Cooldown / quota blocked | 503 | 0.018 s |
| `ag/claude-sonnet-5-5-low` | Cooldown / quota blocked | 503 | 0.019 s |
| `ag/claude-sonnet-5-5-medium` | Cooldown / quota blocked | 503 | 0.017 s |
| `ag/gemini-3.1-pro-high` | Upstream 404 / model tidak ditemukan | 503 | 0.756 s |
| `ag/gemini-3.1-pro-low` | Upstream 404 / model tidak ditemukan | 503 | 1.024 s |
| `ag/gemini-3.6-flash-high` | Upstream 404 / model tidak ditemukan | 503 | 0.901 s |
| `ag/gemini-3.6-flash-low` | Upstream 404 / model tidak ditemukan | 503 | 0.894 s |
| `ag/gemini-3.6-flash-medium` | Upstream 404 / model tidak ditemukan | 503 | 0.616 s |
| `ag/gemini-3.7-flash-high` | Upstream 404 / model tidak ditemukan | 503 | 1.008 s |
| `ag/gemini-3.7-flash-low` | Upstream 404 / model tidak ditemukan | 503 | 0.647 s |
| `ag/gemini-3.7-flash-medium` | Upstream 404 / model tidak ditemukan | 503 | 1.150 s |
| `ag/gemini-3.8-flash` | Berhasil (2/2) | 200 | 4.894 s |
| `ag/gemini-3.8-flash-high` | Berhasil (2/2) | 200 | 5.553 s |
| `ag/gemini-3.8-flash-low` | Berhasil (2/2) | 200 | 3.220 s |
| `ag/gemini-3.8-flash-medium` | Berhasil (2/2) | 200 | 6.289 s |
| `ag/gemini-4-argon-high` | Upstream 404 / model tidak ditemukan | 503 | 0.606 s |
| `ag/gemini-pro-agent` | Upstream 404 / model tidak ditemukan | 503 | 0.933 s |
| `ag/gpt-oss-120b-medium` | Cooldown / quota blocked | 503 | 0.013 s |
| `mmf/mimo-auto` | Model tidak didukung | 400 | 0.363 s |
| `oc/jev-1.13-free` | Kuota free habis | 429 | 0.931 s |
| `oc/muse-spark-1.2-contributor-free` | Model upstream unavailable | 400 | 0.343 s |
| `oc/muse-spark-1.3-contributor-free` | Model upstream unavailable | 400 | 0.280 s |
| `oc/union-alpha` | Model upstream unavailable | 400 | 0.269 s |

## Kesimpulan

Flash Low tercepat dalam sampel ini dan tetap menjadi fallback John. Flash biasa, Medium dan High sekitar 5-6 detik untuk request pendek yang sama. Tidak ada klaim bahwa memilih Low menyelesaikan putaran tool berulang atau konteks besar.

Waktu mulai UTC: 2026-11-04T18:31:31.432201+00:00; selesai UTC: 2026-11-04T18:31:58.919654+00:00. Hasil mentah aman: [results.json](results.json).

Claude/GPT-OSS menampilkan cooldown sekitar 3 jam 53 menit saat diuji. Benchmark tidak melewati cooldown atau mengubah batas akun. Model yang gagal perlu diuji ulang setelah kuota pulih atau katalog diperbaiki; latensi suksesnya belum diketahui.
