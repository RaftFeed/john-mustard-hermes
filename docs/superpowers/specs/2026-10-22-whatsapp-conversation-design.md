# Percakapan WhatsApp dua arah dengan suara Putra

Status: rancangan untuk ditinjau pengguna; belum diimplementasikan.

## Tujuan dan bukti keberhasilan

Rafid dapat berbicara dengan John dalam satu panggilan WhatsApp. John memahami
ucapan bahasa Indonesia, menggunakan konteks serta tool yang diizinkan bagi Rafid,
dan menjawab memakai Fish Audio Putra. Pengguna telah menyetujui rancangan awal
percakapan bergiliran pada 22 Oktober 2026. Panggilan satu arah sudah teruji:
pairing MeowCaller berhasil dan pengguna mengonfirmasi suara Putra terdengar jelas.

Uji penerimaan: dalam satu panggilan, pengguna mengucapkan dua pertanyaan berbeda
secara berurutan dan mendengar dua jawaban yang relevan; pertanyaan kedua dapat
merujuk jawaban pertama. Panggilan berhenti saat ditutup pengguna atau setelah
180 detik. Keberhasilan audio harus dikonfirmasi pengguna, bukan hanya exit code.

## Pilihan pendekatan

1. **Dipilih: audio langsung ke jalur Gemini John yang sudah ada.** MeowCaller
   menerima PCM, John memproses WAV melalui `processChat` dan menghasilkan teks,
   kemudian Fish membuat audio Putra. Tidak memerlukan layanan transkripsi baru.
2. STT terpisah, lalu Hermes teks: transkrip eksplisit tetapi menambah integrasi,
   latensi, dan kemungkinan biaya. Fish ASR bukan bagian dari paket TTS gratis.
3. Streaming realtime dan interupsi: berpotensi lebih responsif, tetapi perlu
   pengelolaan audio simultan dan echo cancellation. Ditunda untuk versi berikutnya.

Versi pertama bergiliran. Ucapan ketika John sedang berpikir atau berbicara tidak
diantrekan. Sapaan awal menjelaskan bahwa pengguna perlu menunggu jawaban selesai.

## Komponen dan alur

- Container Go MeowCaller memakai sesi perangkat yang sudah dipasangkan. Library
  dipin pada commit teruji `cc50ab02964963d44925c1434528eedf501e848a`; pembaruan
  versi protokol saat startup memakai helper dari uji sebelumnya.
- Command percakapan baru memakai `Call.Receive` dengan sink mono float32 16 kHz,
  960 sampel per frame/60 ms. Sink hanya menyalin frame ke buffer terbatas; proses
  jaringan, encoding WAV, dan pemanggilan John dilakukan di worker terpisah.
- Deteksi akhir ucapan memakai energi audio dan jeda. Nilai awal: pre-roll 300 ms,
  ucapan aktif minimum 240 ms, jeda akhir 900 ms, durasi ucapan maksimum 20 detik.
  Ambang energi dapat dikonfigurasi dan perlu dituning lewat uji telepon.
- Go mengubah audio menjadi WAV PCM16 menggunakan standard library. Tidak perlu
  ffmpeg untuk audio masuk atau dependency npm baru.
- Modul Node `src/voice-calls.js` mengelola sesi dan giliran. `src/server.js` hanya
  meneruskan request internal ke modul tersebut. Identitas pemilik, chat ID, dan
  call ID diikat server ketika sesi dibuat, bukan dipercaya dari body request.
- Request audio masuk melalui antrean chat yang sudah digunakan John. Pertahankan
  urutan FIFO dan debounce 1 detik. Hanya satu giliran aktif per panggilan; pesan
  chat biasa tetap mengikuti aturan mailbox yang sudah ada. Hasil giliran suara
  kembali ke container panggilan dan tidak dikirim sebagai teks/VN tambahan.
- Worker memanggil `processChat` dengan store dan rotator milik proses bot aktif,
  konteks Rafid, serta `audio: {buffer, mimetype: 'audio/wav', filename}`. Audio
  mengikuti provider native yang sekarang digunakan John; jangan meneruskan audio
  ke Hermes teks yang belum mendukungnya atau melewati rotasi key.
- Gunakan riwayat chat dan guardrail John yang sama. Jangan membuat LLM atau DB
  penulis paralel. Simpan penanda giliran suara dan jawaban sekali saja; jangan
  mengarang transkrip ucapan yang tidak dikembalikan oleh model.
- Modul Node membuat MP3 lewat Fish `s2.1-pro-free`, voice ID Putra
  `a7fe8190d9f042298c8d585418c09f2d`. API key tetap berada pada bot. Teks jawaban
  yang diucapkan dibatasi agar pendek, dengan instruksi maksimal dua kalimat.
- Audio dikirim sebagai response biner ke Go dan diputar melalui player MeowCaller.
  Buffer di-reset setelah pemutaran; frame masuk dibuang selama berpikir/berbicara
  dan 500 ms setelah playback untuk mengurangi echo. Ini bukan echo cancellation.

## Kontrak internal dan batas akses

- Endpoint POST internal untuk mulai sesi, mengirim giliran, dan menutup sesi;
  endpoint GET internal untuk mengambil status. Tidak dipublikasikan ke internet.
- Bearer acak khusus panggilan, dibandingkan secara timing-safe, tidak dicatat ke
  log. Call ID acak dan nomor tujuan diverifikasi terhadap pemilik serta whitelist.
  Uji awal hanya panggilan keluar ke Rafid; tidak auto-answer panggilan lain.
- Setiap giliran membawa nomor urut. Duplikat ditolak tanpa memanggil LLM/tool
  ulang; request saat giliran masih aktif ditolak. Error tidak menyebabkan retry
  otomatis terhadap mutasi yang mungkin sudah terjadi.
- Batas WAV: 20 detik mono 16 kHz PCM16, maksimum body 700 KiB; validasi header dan
  parameter WAV sebelum enqueue. Response audio dibatasi 5 MiB. URL provider tetap,
  tanpa URL audio bebas, path file dari klien, atau redirect keluar.
- Timeout menjawab panggilan 30 detik; durasi setelah tersambung 180 detik. Batas
  satu giliran 60 detik, Fish 25 detik termasuk pembacaan body. Global call deadline
  mengalahkan semua timeout. Hanya satu panggilan aktif untuk uji awal.

## Lifecycle, kegagalan, dan data

State: dialing → greeting → listening → thinking → speaking → listening → ended.
Transisi diproses secara serial. Saat hangup, batalkan request jaringan yang masih
bisa dibatalkan, hapus buffer, dan abaikan hasil terlambat. Periksa sesi masih aktif
sebelum dispatch tool; mutasi yang sudah selesai tidak dibatalkan atau diulang.

Diam dan suara terlalu pendek tidak memanggil model. Setelah 30 detik tanpa
ucapan, putar satu pengingat singkat; setelah 60 detik diam, tutup panggilan.
Audio tidak jelas meminta pengguna mengulang dan tidak boleh mengarang tugas.
Kegagalan provider ditanggapi dengan audio error singkat yang sudah disiapkan;
dua kegagalan berurutan mengakhiri panggilan. Jika audio fallback juga gagal,
tutup panggilan dan catat error tanpa mencoba panggilan baru otomatis.

Audio mentah hanya di memori, tidak direkam permanen. Log berisi state, durasi,
nomor urut dan kode error; hindari key, QR, audio mentah dan isi percakapan. Sesi
WhatsApp tetap di direktori privat mode 0700 dan database 0600 di luar repository.

## Verifikasi dan peluncuran

1. Tes unit bermakna untuk pembatas audio, pemisah ucapan, echo suppression,
   nomor urut/duplikat, otorisasi, timeout, hangup, dan hasil terlambat.
2. Integrasi memakai provider ganda terkontrol: WAV masuk menghasilkan jawaban MP3;
   mutasi tidak diulang ketika koneksi putus atau request dikirim dua kali.
3. Preflight live audio native Gemini dan Fish Putra sebelum menelepon pengguna.
   Ukur latensi dan hentikan uji bila rute audio provider tidak tersedia.
4. Jalankan `npm test` serta tes Go dan pastikan health bot tetap sehat.
5. Uji satu panggilan keluar maksimal tiga menit dengan Rafid: dua giliran, tindak
   lanjut konteks, diam, ucapan tidak jelas, dan pengguna menutup saat memproses.

Aktivasi lewat konfigurasi fitur yang default-nya nonaktif; hentikan container
percakapan dan nonaktifkan konfigurasi untuk rollback. Panggilan notifikasi teruji
tetap tersedia. Fitur reminder menelepon otomatis, panggilan grup, interupsi saat
John berbicara dan penerimaan panggilan umum di luar cakupan versi pertama.
