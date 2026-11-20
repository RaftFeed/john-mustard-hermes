# Persona John lama dan stiker WhatsApp

Keputusan owner pada 20 November 2026 WIB. Samakan personality dengan John
lama, kembalikan panggilan dan gaya ke default lama, dan utamakan stiker di DM
serta stiker yang dikutip dalam pesan grup yang men-tag John.

Rujukan versi lama adalah RaftFeed/john-mustard pada commit
`5f27b20098faa94caa2bcd207d5baf771d286bd1`. Runtime lama membaca
`config/system-prompt.md` dan menambahkan persona per kontak di
`src/llm/engine.js`. Di Hermes, padanannya adalah `native/host/SOUL.md` dan
`native/plugins/john/persona.py`. Deploy resmi memasang SOUL ke kedua profil
dan menautkan plugin John dari release yang sama.

Rujukan asal nama ada di versi historis `e47e260`. Owner menegaskan bahwa
John Mustard menjelaskan namanya sebagai plesetan John Marston dari Red Dead
Redemption. Referensi TikTok dan Kendrick Lamar melengkapi penjelasan saat
pengguna meminta cerita lebih lengkap.

## Perilaku yang diharapkan

- John menjawab obrolan biasa langsung dalam 1–2 kalimat, tanpa gaya layanan
  pelanggan atau tawaran bantuan penutup. Candaan keluarga ditanggapi sesuai
  pesan terbaru. Catchphrase beremoji asli digunakan untuk sapaan murni dan
  permintaan slogan langsung di DM. Pertanyaan asal nama dijawab langsung.
- DM Rafid memakai Lord/Mas dan gaya Gen Z. Karimah dan Razita mendapat gaya
  Gen Z di DM. Mami dan Papi dipanggil sesuai nama keluarga dengan aku/kamu
  yang hangat. Grup keluarga tetap santun tanpa gw/lu. Identitas berasal dari
  pengirim yang terverifikasi.
- Preferensi lama berhenti memengaruhi persona. Isinya tetap tersimpan sebagai
  catatan. Permintaan perubahan gaya berikutnya memakai
  `preferensi_komunikasi_john` pada scope pengguna yang sah.
- Stiker WebP di DM diteruskan ke vision dan balasan merujuk isi yang terbaca.
  Kutipan stiker dalam pesan grup yang men-tag John memakai media asli yang
  tersedia di cache. Stiker grup tanpa panggilan ke John tetap senyap. Jika
  media sudah tidak tersedia atau gagal dibaca, John menyampaikannya singkat.

## Penyebab dan verifikasi

Pada pin Hermes `4e724ccad491be155fb7cbb8e64eaaee059bf80d`, bridge mengunduh
stiker langsung sebagai WebP. Adapter mengklasifikasikannya sebagai
`MessageType.STICKER`, tapi meneruskan MIME `unknown`. Gateway memilih
lampiran vision berdasarkan MIME. Hook John mengoreksi MIME stiker langsung
yang ada di cache resmi adapter. Jalur kutipan Hermes sudah membawa MIME
`image/webp` untuk media yang ditemukan di cache chat. Cache kutipan terbatas
dan tidak persisten, sehingga kutipan lama bisa kehilangan media setelah restart
atau penggusuran cache.

Uji persona dengan identitas kontak, sapaan DM, permintaan DM, dan candaan
grup. Uji fixture native untuk MIME stiker DM, kutipan grup hanya saat tag,
file cache hilang, dan path di luar cache. Setelah deploy resmi, konfirmasi
perilaku dengan stiker statis yang isinya mudah dibedakan dalam DM dan kutipan
grup yang ditag. Uji animasi secara terpisah untuk mengetahui frame yang bisa
dibaca oleh model aktif.
