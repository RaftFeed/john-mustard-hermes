# Context Project

Disepakati pada 20 November 2026 WIB. Context Project membantu sesi baru
melanjutkan pekerjaan lintas proyek tanpa meminta pengguna mengulang progres.
`john-mustard-hermes` menjadi proyek pertama yang menguji alur ini.

## Repo dan skill

- Buat repo GitHub private `context-project` dengan README singkat dan satu
  catatan Markdown terbaru per proyek. Riwayat Git menyimpan versi terdahulu.
  Verifikasi visibilitas private sebelum mengunggah catatan proyek.
- Buat skill `context-project` dengan nama tampilan **Context Project**. Daftarkan
  di salinan bersama `using-skill` agar agent yang memuat router itu memperoleh
  alur baca dan simpan yang sama.
- Gunakan host, pemilik, dan nama repo dari remote Git `origin` sebagai identitas
  proyek. Bentuk HTTPS dan SSH untuk repo yang sama harus cocok, termasuk jika
  ada akhiran `.git`. Simpan catatan di `projects/<host>/<owner>/<repo>.md` dengan
  segmen yang sudah divalidasi. Jangan menebak identitas dari nama folder ketika
  remote tidak ada atau tidak dapat dikenali.
- `PROJECT_CONTEXT.md` tetap menjadi rujukan konteks dan aturan lokal. Catatan
  pusat berisi keadaan pekerjaan terakhir. Jika keduanya berbeda, cocokkan
  catatan dengan checkout dan bukti terbaru sebelum melanjutkan pekerjaan.

## Mulai sesi proyek

Saat `using-skill` dijalankan pertama kali untuk proyek aktif dalam sesi itu,
skill menarik revisi Git terbaru yang tersedia dan membaca satu catatan yang
sesuai. Simpan salinan lokal agar catatan terakhir tetap bisa dibaca saat
jaringan atau autentikasi bermasalah, dengan statusnya disebut sebagai cache.
Jika proyek belum mempunyai catatan, lanjutkan dengan konteks lokal. Alur
startup tidak membuat catatan, commit, atau push.

## Simpan konteks atau handoff

Permintaan seperti `simpan konteks proyek`, `update konteks proyek`, atau
permintaan handoff lintas sesi memicu penyimpanan. Ikuti manfaat handoff
`terminate` dengan mencatat tujuan, progres, file penting bila relevan,
verifikasi dan revisinya, pekerjaan terbuka, serta langkah berikutnya.
Bedakan perubahan di checkout, hasil tes, dan status deployment. Jangan
membawa token, kredensial, percakapan mentah, data pribadi, atau log mentah.

Baca versi catatan terbaru sebelum memperbaruinya. Commit hanya catatan proyek
aktif, lalu push dan verifikasi commit di remote. Jika remote bergerak selama
penyimpanan, baca ulang dan gabungkan pembaruan yang relevan tanpa force-push.
Laporkan secara jelas jika catatan hanya tersimpan lokal atau push belum
terverifikasi. Penyimpanan konteks tidak mengubah repo proyek aktif.

## Contoh pertama dan kriteria penerimaan

1. Repo tujuan terverifikasi private dengan catatan awal
   `projects/github.com/raftfeed/john-mustard-hermes.md`. Susun catatan ringkas
   dari checkout, `PROJECT_CONTEXT.md`, dan hasil verifikasi yang tersedia.
   Impor hanya contoh ini saat pemasangan awal.
2. Buka sesi baru di `john-mustard-hermes` tanpa menyebut nama skill. Agent
   menemukan handoff melalui `using-skill` dan menyebut langkah berikutnya
   yang tercatat. Catat agent yang benar-benar diuji sebelum menyatakan alur
   startup otomatis bekerja.
3. Jalankan perintah simpan dari proyek contoh. Pastikan remote memuat commit
   baru yang hanya memperbarui handoff proyek tersebut. Jalankan startup lagi
   dan periksa revisi handoff yang dibaca.
4. Uji identitas HTTPS dan SSH yang ekuivalen, repo berbeda dengan nama sama,
   proyek tanpa catatan, dan startup offline dengan cache. Pastikan startup
   tidak mengubah isi repo remote.
