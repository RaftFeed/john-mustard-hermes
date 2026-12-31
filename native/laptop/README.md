# Akses laptop untuk John

John masuk lewat OpenSSH di Tailscale, dari VPS saja. Kunci John dipaksa membuka
`door.ps1`: satu pintu yang mencatat setiap permintaan sebelum menjalankannya.

| Berkas | Guna |
|---|---|
| `install.ps1` | Dijalankan sekali oleh Lord Rafid. `-Undo` mengembalikan berkas kunci. |
| `off.ps1` | Tombol mati. Pintasan Desktop: **Putuskan John**. |
| `on.ps1` | Membuka lagi. Pintasan Desktop: **Sambungkan John**. |
| `door.ps1` | Dipanggil SSH, jangan dijalankan manual. |

Lihat log di laptop:

~~~powershell
Get-Content C:\ProgramData\john-laptop\log.jsonl -Tail 20
~~~

Di VPS, `laptop` adalah pintasan ke `native/scripts/laptop.py`. Alamat dan kunci ada di
`~/.local/share/john-native/laptop.json` (`host`, `key`, dan `address`, yaitu IP Tailscale VPS untuk `laptop put`), di luar repo publik ini. Lognya
`~/.local/share/john-native/laptop-log.jsonl`.

Batasnya: sesi John berjalan sebagai administrator. Log dan tombol mati melacak dan
memutus akses, bukan mengurung John. Jalankan ulang `install.ps1` jika `door.ps1`,
`off.ps1` atau `on.ps1` berubah.

## Memilih komputer

Tambahkan `--host tafu-chan` atau `--host rajidut` setelah `status`, `run`, `put`,
`get` atau `recall`. Tanpa flag, target selalu TAFUCHAN. Konfigurasi lama
dengan satu `host` hanya berlaku untuk TAFUCHAN. Jika target gagal atau Brain
belum tersedia untuk `laptop recall --host rajidut 'topik'`, berhenti di target itu.

## Mengaktifkan target kedua

1. Periksa launcher VPS dan jalankan `laptop status` dengan konfigurasi lama.
2. Di setiap Windows, pastikan hanya ada satu key ed25519 aktif dalam
   `administrators_authorized_keys` dan itu key John sebelum menjalankan
   `install.ps1` sebagai administrator dengan `-From` IP Tailscale VPS.
   Periksa firewall, folder `C:\ProgramData\john-laptop\versions` dan opsi
   `restrict`, `from`, `command` yang memaksa `door.ps1` dengan protokol
   `john-door-1`. Pembatasan sumber saja belum cukup.
3. Cocokkan fingerprint SSH tiap mesin lewat sumber tepercaya dengan
   `known_hosts` VPS. Pastikan sandbox dan kebijakan menolak SSH/SCP langsung
   ke kedua mesin, termasuk melalui IP. Deteksi `_LAPTOP_DIRECT` hanya mencari
   teks `tafu-chan`. Tunda aktivasi sampai perlindungan tersebut terbukti.
4. Cadangkan konfigurasi privat dengan mode 0600. Ganti secara atomik dengan
   berkas mode 0600 berikut setelah mengisi placeholder. Pertahankan tujuan
   pertama dan kapitalisasi persis akun kedua yang diberikan owner.
   Gunakan path absolut key yang sudah ada. Jangan salin isi key.
   `address` adalah IPv4 Tailscale VPS yang harus bisa dihubungi Windows
   saat mengambil berkas dari port sementara.

```json
{
  "key": "<absolute-key-path>",
  "address": "<vps-tailscale-ip>",
  "hosts": {
    "tafu-chan": {"host": "<existing-user>@<existing-peer>"},
    "rajidut": {"host": "<verified-user>@<verified-peer>"}
  }
}
```

## Verifikasi setelah deploy dari sesi owner

```sh
laptop status
laptop status --host tafu-chan
laptop status --host rajidut
```

Dua hasil pertama harus menunjukkan TAFUCHAN. Untuk target kedua periksa
`ok`, `computer` RAJIDUT, `user` dan `admin`. Berhenti jika identitas salah.
Jalankan perintah berikut dan periksa hostname, akun, versi PowerShell serta exit 0.

```sh
laptop run --host rajidut 'hostname; whoami; $PSVersionTable.PSVersion.ToString()'
```

Uji transfer sintetis. Kedua ukuran dan hash harus sama dan `cmp` harus sukses.

```sh
(
  set -e
  workdir="$(mktemp -d)"
  remote="C:\\ProgramData\\john-laptop\\versions\\john-e2e-${workdir##*/}.txt"
  printf 'john multi-host %s\n' "${workdir##*/}" > "$workdir/source.txt"
  laptop put --host rajidut "$workdir/source.txt" "$remote"
  laptop get --host rajidut "$remote" "$workdir/returned.txt"
  sha256sum "$workdir/source.txt" "$workdir/returned.txt"
  cmp "$workdir/source.txt" "$workdir/returned.txt"
)
```

Pastikan `laptop status --host unknown` dan `laptop status --host 127.0.0.1`
ditolak sebelum koneksi. Periksa `host`, `op` dan `exit` pada log VPS untuk
perintah yang lolos parsing. Cocokkan operasi transfer dengan log RAJIDUT
saja. Jangan bagikan log mentah atau hapus berkas uji tanpa izin.
Jika gagal, pulihkan konfigurasi privat lama, cek ulang `laptop status`
dan pertahankan log kedua mesin. Gunakan rollback rilis John jika wrapper
mengalami regresi.
