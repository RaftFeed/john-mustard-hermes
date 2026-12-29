# Dashboard John

Dashboard self-hosted berada di `/dashboard`, pada HTTP server John yang sama.
Tidak ada dependency npm baru atau layanan hosting tambahan.

## Menjalankan

Untuk melihat data contoh terisolasi:

```powershell
npm run dashboard:demo
```

Buka `http://127.0.0.1:4610/dashboard`. URL dan password acak disimpan di
`.runtime/dashboard-preview/access.txt`, yang diabaikan Git. Preview tidak
menjalankan scheduler, provider, atau koneksi WhatsApp. Database contoh berada
di memori dan direset ketika proses dimulai ulang. Berkas contoh berada di `.runtime`.

Untuk data John yang sesungguhnya, isi `DASHBOARD_PASSWORD` di `.env` dengan
password unik minimal 16 karakter, kemudian jalankan/restart John. Dashboard
dinonaktifkan bila password belum diisi; `DASHBOARD_ENABLED=false` mematikannya.
Dalam Compose migrasi, alamat lokalnya `http://127.0.0.1:4600/dashboard`.

Untuk reverse proxy HTTPS privat, tetapkan `DASHBOARD_ORIGIN` ke origin tepat,
misalnya `https://john.example.com`, dan `DASHBOARD_SECURE_COOKIE=true`.
Cookie sesi HttpOnly, SameSite Strict, berlaku delapan jam. Perubahan membutuhkan
origin yang cocok dan token CSRF. Lima login gagal dibatasi selama 15 menit.
Dashboard khusus owner; sesi tidak diberikan kepada kontak WhatsApp.

## Yang tersedia

- Ringkasan: jumlah tugas, reminder berikutnya, turn aktif, error terbaru, uptime,
  penggunaan memori, dan status konfigurasi integrasi.
- To-do: tambah, edit, tandai selesai, buka lagi, hapus, cari, dan filter pemilik.
  Mutasi memakai ID database asli, bukan nomor urut daftar WhatsApp.
- Agenda: acara, reminder, pengulangan yang didukung John, edit, dan hapus.
  Reminder yang sudah terkirim hanya dijadwalkan ulang bila owner mencentang
  pilihan tersebut. Item yang sedang diproses scheduler tidak dapat diedit.
- Knowledge: catatan dengan pencocokan nama yang tepat; upload dokumen sampai
  6 MB, ringkasan manual, metadata, unduh attachment, arsip dan pemulihan dokumen.
  Upload dashboard tidak otomatis menjalankan OCR/embedding.
- System prompt: draft terpisah dari prompt aktif, perbandingan perubahan,
  aktivasi dengan pemeriksaan konflik, riwayat dan rollback. Override disimpan
  di SQLite dan dipakai oleh engine legacy maupun Hermes pada turn berikutnya.
  Konteks pembicara, grup, skills, dan format WhatsApp tetap disusun John.
- Skills: editor SOP, sinkronisasi markdown, arsip, pembacaan versi, rollback,
  serta baca/setujui/tolak proposal. Skill terarsip tetap dapat dipulihkan.
- MCP: koneksi HTTP HTTPS publik, enable/disable, daftar tools yang diizinkan,
  tes initialize/tools-list, hasil discovery, riwayat dan rollback konfigurasi.
  `john` adalah koneksi wajib dan tidak dapat ditimpa.
- Kontak: tambah, edit nomor/peran/hubungan/konteks, dan hapus. Kontak bawaan
  konfigurasi repo dapat dimuat kembali saat restart sesuai perilaku Storage lama.
- Aktivitas: turn, scope, engine, tools, durasi/hasil tools, error yang disensor,
  serta audit perubahan dashboard. Dua ribu turn terbaru disimpan. Log lama tetap
  tersedia dan tidak dihapus. Reasoning internal dan environment tidak ditampilkan.
- Pengaturan: pilih engine baru tanpa mengulang aksi, lihat runtime dan status deploy.

Pemilik dapat melihat semua scope di dashboard, dengan label pribadi/grup yang
jelas. Hak pengguna WhatsApp tetap diperiksa oleh John. Data pribadi vault tidak
bisa diberi pemilik grup. Semua query memakai prepared statements dan tidak ada
endpoint SQL, shell, file path bebas, atau pengeditan API key.

## MCP dan secrets

Secret memakai referensi environment variable seperti `MCP_NOTION_TOKEN`.
Nilainya diisi pada environment John atau `.env`, bukan disimpan dalam konfigurasi
dashboard. Variabel di luar awalan `MCP_` tidak dapat dipilih. URL harus HTTPS publik
tanpa username/password, query secret, atau alamat internal. Transport stdio tidak
tersedia pada dashboard ini.

Konfigurasi benar-benar diteruskan ke HERMES_HOME worker terisolasi berikutnya,
beserta allowlist tools; sekadar tersimpan tidak diberi label terhubung. Hasil tes
disertai waktu pemeriksaan dan dihapus ketika konfigurasi berubah. Tes koneksi
hanya melakukan discovery. Konfigurasi/secret eksternal yang tidak tersedia
dilewati agar koneksi John tetap bekerja; UI menampilkan hasil pemeriksaan turn.
Keberhasilan tools eksternal berasal dari laporan server MCP, bukan verifikasi
database John. Guardrail mutasi database John tetap berlaku.

## Rollback engine

Pilihan dashboard disimpan sebagai `dashboard.engine` dan mengalahkan default
`CHAT_ENGINE`. Pilih Legacy di Pengaturan untuk rollback. Jika memakai konfigurasi
environment untuk rollback, hapus setting override tersebut terlebih dahulu;
mengubah environment saja tidak menimpa pilihan dashboard yang sudah tersimpan.

## Verifikasi

Tes API mencakup login/CSRF/origin/logout/rate limit, scope dan ID asli, penghapusan
catatan tepat, penguncian reminder, prompt conflict/rollback, skills/disk/proposal,
vault attachment/arsip, referensi secret MCP, dan pencatatan aktivitas.
Jalankan `npm test`. Smoke test Hermes asli tersedia melalui
`node scripts/smoke-hermes.js .runtime/venv/Scripts/python.exe`.
Build container dan pengujian WhatsApp produksi tidak dilakukan oleh demo.

## Hasil verifikasi lokal — 21 Oktober 2026

- `npm test`: 170 tes Node lulus, seluruh self-test modul dan runner lulus,
  serta 4 tes bridge Python lulus. Tidak ada tes lama yang dilemahkan.
- Smoke runtime Hermes asli: dua callback provider dan tepat satu mutasi to-do
  yang terverifikasi; model memakai test double tanpa kredensial produksi.
- Konfigurasi Compose profil Hermes valid; Docker daemon belum berjalan,
  sehingga image/container belum diuji.
- Browser desktop: login, pembuatan tugas, penyimpanan draft prompt, navigasi
  knowledge/vault/arsip, proposal skills, editor MCP, agenda, kontak, dan runtime.
  CSS responsif tersedia; viewport ponsel belum diverifikasi secara visual karena
  kontrol ukuran viewport tidak tersedia pada browser pengujian ini.
- Koneksi MCP eksternal dengan secret nyata dan WhatsApp produksi belum diuji.

## Redesign monokrom

Dashboard memakai tipografi John Narrow, Rye, dan DM Sans, palet hitam-putih,
serta ilustrasi cowboy monokrom pada bidang Three.js r180. Aset disimpan lokal; tidak ada
npm dependency baru, CDN runtime, atau perubahan ke engine/personality John.
Sumber dan lisensi tercatat di `dashboard/ASSETS.md`.
Bidang ilustrasi dirender saat ukuran panel atau pointer berubah. Reduced motion mematikan
respons geraknya; tanpa WebGL dashboard tetap bekerja dengan tampilan pengganti.

Verifikasi redesign: `npm test` lulus (170 Node, self-test modul/runner, 4 Python),
aset ilustrasi tampil di browser, dan pemeriksaan desain mekanis tanpa temuan.
Review terpisah menilai tiga perbaikan selesai: lebar tabel saat editor terbuka,
nama dialog untuk pembaca layar, dan pemulihan status loading. Viewport ponsel
belum diverifikasi secara visual.

Font heading Hermes yang sebenarnya adalah Rules Gothic Condensed (Blaze Type).
John Narrow adalah alternatif Roboto Flex yang dipersempit, bukan font Hermes asli.
Ilustrasi cowboy mengacu pada John Marston/RDR2 dan dihasilkan khusus untuk UI.
Browser pada lebar pengguna 699 px diperiksa: judul dan figur berdampingan, tabel
bergulir di dalam region, dan halaman tidak melebar.

Potret John sekarang dirender sebagai ASCII memakai AsciiEffect resmi Three.js.
Gerakkan pointer, klik, atau tekan Enter/Space untuk mengubah sudutnya. Reduced
motion mempertahankan versi diam. Jika WebGL tidak tersedia, ilustrasi asli tampil.
