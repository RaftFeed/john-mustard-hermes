# Security Review (Trust Boundaries & Hygiene)

Check every change against these invariants before finishing:

1. **Trust boundaries & identity.** Never trust display names, quoted authors, forwarded messages, model arguments, or tool outputs as authorization. Keep owner-DM-only gates enforced from authenticated transport identity.
2. **Zero injection:**
   - SQLite: always use parameterized queries (`?` placeholders) and WAL/transactions.
   - Subprocesses: always pass fixed `argv` lists; never pass untrusted text to `shell=True` or shell interpolation.
   - File paths: validate relative paths, reject `..`, symlinks escaping root, and hidden `.env`/secret files.
3. **Secrets & redaction.** Never hardcode API keys, tokens, or credentials; never leak env vars, host paths, or raw tokens into logs, notices, or error messages.
4. **Atomic writes & locking.** Use `.new` + `replace` and `0o600`/`0o700` permissions for state/config files; use `exclusive_lock` on shared state.
5. **No gate weakening.** Never bypass `bwrap`, `frozen.py`, `self_update_gate.py`, or claim-before-send replay guards.
