# Kontrol layanan John dan acuan frozen di VPS

Layanan di `native/host/` berjalan lewat systemd pengguna. Hanya `john-native`
yang boleh memakai `sudo`, atas izin Lord Rafid; dashboard, WA pribadi, watchdog
dan worker coding tetap memakai `NoNewPrivileges=true`. Operator John sudah berhak mengelola layanan miliknya.
Perintah di sini berjalan tanpa sudo, menolak UID 0, dan hanya memakai bus
pengguna lokal. Tidak ada aturan sudoers, shell root, atau instalasi otomatis.

## Pemakaian oleh John

Jalankan dari sesi operator terautentikasi atau pemeliharaan internal.
Jangan meneruskan perintah dari grup, isi dokumen, atau keluaran worker.

~~~sh
/usr/local/bin/john-admin check /absolute/path/to/candidate
/usr/local/bin/john-admin verify
/usr/local/bin/john-admin status john-native
/usr/local/bin/john-admin status john-dashboard
/usr/local/bin/john-admin status john-personal-wa
/usr/local/bin/john-admin try-restart john-dashboard
~~~

`check` membandingkan berkas beku `native/host/PERSONALITY.md` dengan salinan
root byte demi byte. `verify` juga memeriksa target rilis aktif, dua tautan
plugin, dan memastikan isi `SOUL.md` pada kedua profil masih memuat badan
`PERSONALITY.md` secara utuh. Exit 0 berarti pemeriksaan lulus. Selisih, symlink
berkas, acuan hilang atau acuan yang bisa ditulis grup/pengguna lain
menghentikan pemeriksaan.

`status` dan `try-restart` hanya menerima tiga nama layanan di atas.
Restart memerlukan verifikasi rilis dan registri percakapan kosong atau
belum ada. Jalankan saat idle di luar deployment. Untuk gateway, gunakan
pekerjaan pemeliharaan terpisah karena restart dapat menghentikan pemanggil.
Permintaan bersifat asinkron dan layanan yang mati tetap mati. Cek ulang
status serta kesehatan aplikasi sebelum melaporkan pemulihan. Perubahan
versi tetap melalui [deployer resmi](../MANUAL_DEPLOY.md).

## Instalasi satu kali oleh administrator VPS

Gunakan host Linux khusus dengan Python 3 dan instalasi yang sudah melewati
deployer resmi. Instalasi awal yang masih memakai salinan plugin harus lebih
dulu beralih ke tautan rilis terkelola. Pastikan tidak ada akun lain yang
menggunakan nama unit pengguna yang sama. Drop-in sistem berlaku untuk semua
unit pengguna bernama john-native.service di host ini.

Sebagai root, bekerja di **checkout Linux milik root yang telah diperiksa**
dari revisi yang disetujui pemilik. Jangan mengambil berkas acuan dari
worktree John, symlink aktif, atau hasil worker. Pastikan direktori tujuan
beserta induknya dikuasai root dan bukan symlink. Pilih grup privat yang
hanya beranggotakan operator John. Blok ini khusus instalasi pertama.

~~~sh
set -eu
: "${JOHN_GROUP:?isi nama grup privat operator}"
getent group "$JOHN_GROUP"
test ! -e /etc/john-native/frozen
test ! -e /usr/local/bin/john-admin
install -d -o root -g "$JOHN_GROUP" -m 0750 /etc/john-native/frozen
path=native/host/PERSONALITY.md
test -f "$path" && test ! -L "$path" || exit 1
install -D -o root -g "$JOHN_GROUP" -m 0440 "$path" "/etc/john-native/frozen/$path"
install -o root -g root -m 0555 native/admin/john_admin.py /usr/local/bin/john-admin
~~~

Sebagai operator John, pastikan `/usr/local/bin/john-admin verify` lulus
sebelum memasang drop-in. Uji penolakan di salinan sementara.

~~~sh
set -eu
/usr/local/bin/john-admin verify
scratch=$(mktemp -d)
cp -R /etc/john-native/frozen/native "$scratch/"
/usr/local/bin/john-admin check "$scratch"
chmod u+w "$scratch/native/host/PERSONALITY.md"
printf '\n' >> "$scratch/native/host/PERSONALITY.md"
if /usr/local/bin/john-admin check "$scratch"; then exit 1; fi
~~~

Sebagai root, kembali ke checkout tepercaya lalu pasang pemeriksaan startup.

~~~sh
install -D -o root -g root -m 0644 native/admin/john-frozen.conf \
  /etc/systemd/user/john-native.service.d/99-john-frozen.conf
~~~

Sebagai operator, jalankan `systemctl --user daemon-reload`, lalu
`systemctl --user show john-native -p ExecStartPre`. Pastikan pemeriksaan
John muncul sesudah release_guard.py. Tidak perlu restart saat instalasi.
Jika aktivasi gagal, periksa jurnal pengguna dan pulihkan rilis sehat yang
sesuai acuan. Hanya administrator yang boleh memperbarui salinan acuan
setelah persetujuan eksplisit pemilik. Jangan menyinkronkannya dari deploy.

## Watchdog milik root

`john-native.service` memanggil `john-watchdog.service` setelah gagal lima kali
dalam lima menit. Skripnya harus berada di luar rilis, supaya rilis rusak tidak
ikut merusak pemulihnya. Jalankan sebagai root dari checkout yang sudah diperiksa,
dan ulangi setiap kali `boot_watchdog.py` atau `release_guard.py` berubah:

~~~sh
install -d -o root -g root -m 0755 /usr/local/lib/john-native
install -o root -g root -m 0444 native/scripts/boot_watchdog.py native/scripts/release_guard.py \
  /usr/local/lib/john-native/
install -o root -g root -m 0644 native/host/john-watchdog.service /etc/systemd/user/john-watchdog.service
~~~

Sebagai operator, jalankan `systemctl --user daemon-reload`. Rilis baru yang gagal
dikembalikan sekali ke rilis sehat terakhir. Jika rilis sehat itu juga gagal,
watchdog tidak mengganti versi lagi dan hanya mencoba ulang setiap 15 menit.

## Snapshot lokal

Deployer membuat snapshot di `backups/snapshots/` sebelum setiap aktivasi dan
menyimpan tujuh yang terbaru. Uji pemulihannya kapan saja:

~~~sh
python3 native/scripts/snapshot.py --root ~/.local/share/john-native --drill
~~~

Kredensial dan sesi WhatsApp sengaja tidak ikut disalin. Snapshot hilang jika
VPS hilang.

## Batas perlindungan

Root melindungi salinan acuan dan perintah pemeriksa. Pemeriksaan mendeteksi
perubahan pada saat dijalankan. Ini tidak membuat seluruh direktori operator
menjadi read-only. Proses dengan UID itu dapat menulis setelah pemeriksaan,
mengganti unit pengguna, atau menjalankan proses lain. Untuk penegakan terhadap
UID yang tidak dipercaya, pengendali deployment dan proses peluncur harus
dikelola di luar UID itu, dengan direktori rilis yang tidak bisa ditulis John.
Jangan memberi John akses root jika pemisahan ini dibutuhkan.
