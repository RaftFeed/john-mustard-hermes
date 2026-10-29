"""Cancel only an authenticated turn's isolated owner process group."""
import os
from pathlib import Path
import signal
import sys

token = sys.argv[1]
if len(token) != 64 or any(c not in "0123456789abcdef" for c in token): raise SystemExit(1)
try:
    pid = int((Path("/state/runs") / token).read_text())
    if b"/bridge/owner_entry.py" in Path(f"/proc/{pid}/cmdline").read_bytes() and os.getpgid(pid) == pid:
        os.killpg(pid, signal.SIGTERM)
except (OSError, ValueError): pass
