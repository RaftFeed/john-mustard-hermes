# Benchmark ulang 9Router VPS - 5 November 2026 WIB

Dijalankan via SSH pada VPS 168.110.213.231, endpoint 9Router pada loopback VPS port 20128. Bukan instance laptop.

Mulai UTC 2026-11-04T18:34:12.424443+00:00, selesai UTC 2026-11-04T18:34:51.549898+00:00. Katalog: 30 model chat; total 38 request.

Prompt: Jawab dalam bahasa Indonesia, tepat satu kalimat singkat: apa manfaat membuat daftar tugas harian?

Metode: streaming, 256 output token, concurrency 2, timeout baca 30 detik. Semua model diuji sekali; model berhasil dilanjutkan sampai tiga sampel. Pool akun dipilih normal oleh 9Router, bukan akun dipaksa satu per satu. Tidak mengubah model, credential, account enablement atau konfigurasi John.

## Hasil yang berhasil

| Model | Median mulai teks | Median selesai | Sampel selesai |
| --- | ---: | ---: | --- |
| `ag/gemini-3.8-flash-low` | 2.26 s | 2.29 s | 2.285 / 1.811 / 3.441 s |
| `ag/gemini-3.8-flash` | 5.05 s | 5.08 s | 4.821 / 5.779 / 5.078 s |
| `ag/gemini-3.8-flash-medium` | 5.20 s | 5.23 s | 5.223 / 5.233 / 5.569 s |
| `ag/gemini-3.8-flash-high` | 6.02 s | 6.04 s | 6.846 / 5.653 / 6.035 s |

## Seluruh model yang gagal

| Model | HTTP | Alasan | Waktu penolakan |
| --- | ---: | --- | ---: |
| `ag/claude-opus-4-6-thinking` | 503 | Cooldown kuota | 0.009 s |
| `ag/claude-opus-5-5` | 503 | Cooldown kuota | 0.016 s |
| `ag/claude-opus-5-5-high` | 503 | Cooldown kuota | 0.015 s |
| `ag/claude-opus-5-5-low` | 503 | Cooldown kuota | 0.015 s |
| `ag/claude-opus-5-5-medium` | 503 | Cooldown kuota | 0.020 s |
| `ag/claude-sonnet-4-6` | 503 | Cooldown kuota | 0.016 s |
| `ag/claude-sonnet-5-5` | 503 | Cooldown kuota | 0.015 s |
| `ag/claude-sonnet-5-5-high` | 503 | Cooldown kuota | 0.023 s |
| `ag/claude-sonnet-5-5-low` | 503 | Cooldown kuota | 0.030 s |
| `ag/claude-sonnet-5-5-medium` | 503 | Cooldown kuota | 0.027 s |
| `ag/gemini-3.1-pro-high` | 503 | Upstream 404 | 1.000 s |
| `ag/gemini-3.1-pro-low` | 503 | Upstream 404 | 1.233 s |
| `ag/gemini-3.6-flash-high` | 503 | Upstream 404 | 1.166 s |
| `ag/gemini-3.6-flash-low` | 503 | Upstream 404 | 0.662 s |
| `ag/gemini-3.6-flash-medium` | 503 | Upstream 404 | 1.220 s |
| `ag/gemini-3.7-flash-high` | 503 | Upstream 404 | 1.202 s |
| `ag/gemini-3.7-flash-low` | 503 | Upstream 404 | 1.221 s |
| `ag/gemini-3.7-flash-medium` | 503 | Upstream 404 | 0.862 s |
| `ag/gemini-4-argon-high` | 503 | Upstream 404 | 1.226 s |
| `ag/gemini-pro-agent` | 503 | Upstream 404 | 0.084 s |
| `ag/gpt-oss-120b-medium` | 503 | Cooldown kuota | 0.011 s |
| `mmf/mimo-auto` | 400 | Model tidak didukung | 0.295 s |
| `oc/jev-1.13-free` | 429 | Limit penggunaan free | 0.771 s |
| `oc/muse-spark-1.2-contributor-free` | 400 | Model unavailable | 0.266 s |
| `oc/muse-spark-1.3-contributor-free` | 400 | Model unavailable | 0.298 s |
| `oc/union-alpha` | 400 | Model unavailable | 0.268 s |

## Batas interpretasi

- Empat varian Flash berhasil, 26 model gagal. Latensi penolakan tidak berarti model cepat menjawab.
- Tiga sampel adalah smoke benchmark, bukan p95 atau peringkat kualitas.
- Prompt pendek identik memungkinkan cache. Trafik VPS lain bisa memengaruhi pengukuran.
- Angka ini tidak mencakup antrean WhatsApp, system prompt besar, multi-tool loop atau delegasi agent.
- Benchmark memakai pool otomatis termasuk failover yang sudah ada, tanpa isolasi akun tertentu.
- Fallback John tetap Gemini Flash Low. Tidak ada perubahan runtime dari benchmark ini.

[Data mentah](results.json).
