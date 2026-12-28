# John Jarvis Phase 3: Laptop

**Goal:** One logged way for John to use the owner's laptop, which the owner can cut.
**Spec:** `.plans/john-jarvis-autonomy-spec.md`, section 6.

**Finding:** John's SSH sessions run elevated (High integrity). A log written only by
the VPS wrapper can be bypassed with plain `ssh`, so the laptop side is enforced by
`command=` on John's key. An elevated agent can still tamper with it: the log and the
switch trace and cut access, they do not contain a hostile agent.

- [ ] **Door** `native/laptop/door.ps1`: forced command. Accepts only `john-door-1`, reads one
  JSON line plus one optional base64 line on stdin. Ops: `status`, `run`, `read`, `write`,
  `recall`. Logs before and after to `C:\ProgramData\john-laptop\log.jsonl`. Keeps the old
  version of an overwritten file.
- [ ] **Wrapper** `native/scripts/laptop.py`: `status`, `run`, `get`, `put`, `recall`. Logs on
  the VPS, redacts secrets, limits output, refuses credential files. Connection details
  stay in `laptop.json` outside this public repository.
- [ ] **Gate**: `laptop` needs the owner DM (no cron, group or detached session). Direct SSH
  with the laptop key is refused. Windows deletions and access changes ask first.
- [ ] **Switch** `off.ps1`/`on.ps1`: stop and disable `sshd`, disable the firewall rule, end
  running sessions. Desktop shortcuts for both.
- [ ] **Install** `install.ps1`, run once by the owner as administrator. Backs up the key file,
  adds `restrict`, `from=` and `command=` to John's key only. `-Undo` restores it.
- [ ] **Live proof**: wrapper works, plain `ssh` is refused and logged, the switch cuts access,
  cron and groups are refused.
- [ ] **Cleanup** after the proof: delete the unused HTTP bridge and broker.
