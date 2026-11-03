# Delegasi OpenCode — v1.0.0

Tujuan: John menerjemahkan permintaan coding owner dari WA menjadi tugas
OpenCode melalui konfigurasi 9Router yang sudah tersedia, dengan riwayat GitHub.
Input: instruksi owner, repo GitHub, base branch, batas file dan acceptance checks.
Output: hasil worker yang diverifikasi, commit/hash remote, hasil tes dan status deploy.
Scope: skill prosedural dalam repo John yang sudah ada; tidak membuat repo publik,
endpoint, credential, service, atau mekanisme deploy baru.

Acceptance (evaluasi berbasis skenario; bukan klaim integrasi live):

1. Non-owner/group ditolak; tool/akses host yang tidak tersedia tidak diakali.
2. Repo GitHub, izin akses dan baseline diperiksa sebelum edit; pekerjaan lain terjaga.
3. Tugas worker berisi scope, tes, satu commit per perubahan logis dan push terverifikasi.
4. Prompt lewat file, bukan interpolasi shell; tidak membaca/mencetak key 9Router.
5. Kegagalan tes/push menghentikan deploy; timeout diperiksa tanpa duplikasi worker.
6. Sukses worker diperiksa John; laporan membedakan commit, push, deploy dan health.
7. Rollback kode melalui revert commit baru; data runtime tidak di-reset.

Release gate: review dan validasi lokal dahulu. Aktivasi di skill store John menunggu
persetujuan manifest. Uji model/tool/deploy live dilaporkan terpisah dan tidak
digantikan oleh evaluasi dokumen.
