# Local Windows Machine Bridge (Tailscale + Brain Security)

Menghubungkan John Mustard di VPS ke PC Windows lokal secara aman tanpa membuka port publik.

## Lapisan Keamanan (Referensi Arsitektur `brain`)
- **Transport**: Loopback (`127.0.0.1`/`localhost`) atau **Tailscale CGNAT (`100.64.0.0/10`)**. Host publik, LAN (`192.168.x.x`), dan `0.0.0.0` ditolak keras.
- **Auth**: Bearer token minimal 16 karakter (`hmac.compare_digest`), ditambah batas **Owner DM only** di `john_local_machine` dan auth owner + CSRF di Dashboard.
- **Directory Whitelist**: Semua path harus absolut dan berada di dalam `--allow-root` (symlink escape dan `..` traversal ditolak).
- **Secret Guard**: File sensitif (`.env`, `id_ed25519`, `*.pem`, `credentials.json`, dll.) diblokir. Output `read_file`, `run_command`, dan `brain_*` otomatis melewati `secret_guard.redact_text()` sebelum keluar dari laptop.
- **Kill Switch**: Buat file marker `~/.agents/cache/john-laptop/remote.disabled` untuk memutus semua akses remote seketika.
- **Audit & Undo**: Metadata setiap request dicatat ke `audit.jsonl`; overwrite `write_file` menyimpan snapshot versi lama ke `versions/`.
- **Default `ask-every-time`**: `write_file` dan `run_command` **selalu** butuh persetujuan eksplisit (TTL 10 menit). `brain_recall`/`brain_search` bersifat read-only dengan label `untrusted_data: true`.

## Mode 1: Tailscale HTTP Bridge (Disarankan)
1. Di Windows:
   ```powershell
   .\native\local_machine\start_tailscale_bridge.ps1 -AllowRoots "C:\Users\rafid\Downloads\_Repos" -Token "<token-acak-min-16>"
   ```
2. Di VPS (`.env` profil owner):
   - `JOHN_LOCAL_BRIDGE_URL=http://<tailscale-ip-laptop>:4720`
   - `JOHN_LOCAL_BRIDGE_TOKEN=<token-acak-min-16>`

## Mode 2: SSH `ForceCommand` JSON Broker (Ala `brain.py`)
Tambahkan key VPS khusus ke `authorized_keys` laptop:
```text
command="python C:/path/to/native/local_machine/laptop_broker.py --allow-root C:/Users/rafid/Downloads/_Repos",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA...
```
Mutasi (`write_file`/`run_command`) ditolak kecuali flag `--allow-mutations` dipasang DAN payload mengirim `"confirm": true`.

## Mode 3: Reverse SSH Tunnel (Fallback)
```powershell
.\native\local_machine\start_tunnel.ps1 -VpsHost <ip-vps> -VpsUser <user> -AllowRoots "C:\Users\rafid\Downloads\_Repos" -Token "<token>"
```
