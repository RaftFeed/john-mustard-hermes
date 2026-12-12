# Local Windows Machine Bridge

Menghubungkan John Mustard di VPS ke PC Windows lokal secara aman tanpa membuka port publik.

## Arsitektur Keamanan
- **Transport**: Reverse SSH tunnel (`-R 127.0.0.1:4720:127.0.0.1:4720`) dari Windows ke VPS. Daemon Windows (`bridge_daemon.py`) hanya bind di `127.0.0.1`.
- **Auth**: Bearer token minimal 16 karakter (`hmac.compare_digest`), ditambah batas **Owner DM only** di `john_local_machine` dan auth owner + CSRF di Dashboard.
- **Directory Whitelist**: Semua path harus absolut dan berada di dalam `--allow-root` (symlink escape dan `..` traversal ditolak).
- **Default `ask-every-time`**: Semua operasi (`list_dir`, `read_file`, `write_file`, `run_command`) masuk antrean persetujuan (TTL 10 menit).
- **Per-Session Read-Only Toggle**: Jika `read_only_auto` diaktifkan (maks 240 menit), hanya `list_dir` dan `read_file` yang langsung dieksekusi; `write_file` dan `run_command` **selalu** butuh persetujuan eksplisit.

## Setup
1. Di VPS (env profil owner / `.env`):
   - `JOHN_LOCAL_BRIDGE_URL=http://127.0.0.1:4720`
   - `JOHN_LOCAL_BRIDGE_TOKEN=<token-acak-min-16-karakter>`
2. Di Windows:
   ```powershell
   .\native\local_machine\start_tunnel.ps1 -VpsHost <ip-vps> -VpsUser <user> -AllowRoots "C:\Users\rafid\Downloads\_Repos" -Token "<token>"
   ```
3. Cek status & setujui aksi lewat WA DM owner (`john_local_machine`) atau Dashboard **Pengaturan → Mesin Lokal (Windows Bridge)**.
