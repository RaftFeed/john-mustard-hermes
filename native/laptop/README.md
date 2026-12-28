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
