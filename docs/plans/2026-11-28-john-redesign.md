# John Mustard Redesign — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform John's monolithic 348-line SOUL.md into a 5-layer modular architecture with frozen personality/secretary, extensible knowledge/plugins, unified renderer, and context-aware message handling.

**Architecture:** Split SOUL.md into PERSONALITY.md + SECRETARY_RULES.md (frozen, loaded as the new SOUL.md). Add `knowledge/` markdown tree mirroring SQLite data for LLM context. Refactor native plugins into `plugins/` with manifests. Implement pending-action buffer for context continuity. Lock frozen files from all self-update paths.

**Tech Stack:** Node.js 22 (zero npm deps, ADR 001), Python 3.12+ (native plugins), SQLite WAL mode, WhatsApp via WAHA.

## Global Constraints

- Zero npm dependencies — Node.js 22 built-ins only (ADR 001)
- Fast commands `#` stay in `src/commands.js` (no LLM)
- `npm test` must pass after every task. Never weaken or delete existing tests.
- Database: prepared statements only, WAL mode, safe migrations.
- All times WIB (Asia/Jakarta, UTC+7). ISO 8601 with `+07:00` offset.
- Python tests: `python -m pytest native/tests/ -q`

---

## File Structure

### New files to create

```
native/host/PERSONALITY.md          ← Layer 1: frozen personality (~60 lines)
native/host/SECRETARY_RULES.md      ← Layer 2: frozen secretary rules (~120 lines)
native/plugins/john/frozen.py       ← FROZEN_FILES list + path checker
native/plugins/john/knowledge.py    ← Knowledge loading + keyword search
native/tests/test_frozen_files.py   ← Tests for frozen-file enforcement
native/tests/test_knowledge.py      ← Tests for knowledge loading
native/tests/test_pending_action.py ← Tests for context continuity
scripts/migrate_knowledge.py        ← One-time SQLite → knowledge/ markdown migration
knowledge/                          ← Directory tree (people/, facts/, preferences/, tools/, world/, learned/)
knowledge/tools/inventory.md        ← Master tool inventory
plugins/_playground/_inventory.md   ← John's playground index
```

### Files to modify

```
native/host/SOUL.md                 ← Slim down to personality + secretary only
native/plugins/john/persona.py      ← Add knowledge context loading via channel_prompt
native/plugins/john/quick_lists.py  ← Unified renderer (hybrid Python/Node.js style)
native/plugins/john/inbound.py      ← Add pending-action buffer check
native/plugins/john/schemas.py      ← Add knowledge tools to schema
native/plugins/john/workflow.py     ← Add FROZEN_FILES enforcement
native/plugins/john/workflow_tool.py ← Add FROZEN_FILES enforcement
src/queue.js                        ← Add semantic coalescing logic
src/db.js                           ← Update Node.js formatters to match unified renderer
native/scripts/john_dashboard.mjs   ← Update SOUL.md path references
native/plugins/john/deploy_host.py  ← Update deploy to handle new file structure
```

---

### Task 1: Extract PERSONALITY.md from SOUL.md

**Files:**
- Create: `native/host/PERSONALITY.md`
- Modify: `native/host/SOUL.md`
- Test: manual diff — personality content preserved, operational content removed from PERSONALITY.md

**Interfaces:**
- Consumes: current `native/host/SOUL.md` lines 1-69 (personality content)
- Produces: `native/host/PERSONALITY.md` — standalone personality file matching spec Layer 1 content table

- [ ] **Step 1: Create PERSONALITY.md**

Extract lines 1-69 of current SOUL.md (identity, language, tone, humor, catchphrase, sticker, format, AI identity, ownership rules) into `native/host/PERSONALITY.md`. Content must match the spec's Layer 1 table exactly. Remove all tool instructions, deployment procedures, self-update rules, approval policies, technical architecture details, operational micro-rules, and workflow/delegation instructions.

The file should contain:
- Core identity (John Mustard = plesetan John Marston RDR, TikTok, Kendrick references)
- Catchphrase with exact emoji and trigger rules (DM-only for greetings)
- Language rules (Indonesian casual, 1-2 kalimat, sat-set)
- Tone per person table (Rafid/Karimah/Razita → Gen Z, Mami/Papi → aku/kamu, grup → santun)
- Humor rules (satiris kering, context-dependent)
- Anti-patterns (DILARANG list)
- Sticker handling
- WhatsApp format rules
- AI identity disclosure
- Ownership pronoun rules

- [ ] **Step 2: Verify no operational content leaked into PERSONALITY.md**

Grep `PERSONALITY.md` for forbidden terms: `tool`, `deploy`, `self-update`, `approval`, `workflow`, `delegate`, `OpenCode`, `terminal`, `commit`, `push`, `restart`, `cron`, `john_tasks`, `john_agenda`, `john_notes`, `john_vault`, `john_logbook`, `john_contacts`, `john_workflow`, `john_briefing`, `cronjob_manage`, `Sheets`, `spreadsheet`, `keuangan`. None should appear.

```bash
grep -ciE 'deploy|self.update|approval|workflow|delegate|opencode|terminal|commit|push|restart|cron|john_(tasks|agenda|notes|vault|logbook|contacts|workflow|briefing)|cronjob|spreadsheet|keuangan' native/host/PERSONALITY.md
# Expected: 0
```

- [ ] **Step 3: Commit**

```bash
git add native/host/PERSONALITY.md
git commit -m "feat: extract PERSONALITY.md from SOUL.md (Layer 1)"
```

---

### Task 2: Extract SECRETARY_RULES.md from SOUL.md

**Files:**
- Create: `native/host/SECRETARY_RULES.md`
- Modify: `native/host/SOUL.md`
- Test: manual diff — secretary rules preserved

**Interfaces:**
- Consumes: current `native/host/SOUL.md` lines 70-348 (secretary/operational content)
- Produces: `native/host/SECRETARY_RULES.md` — deterministic behavioral contract matching spec Layer 2

- [ ] **Step 1: Create SECRETARY_RULES.md**

Extract secretary behavioral rules from SOUL.md into `native/host/SECRETARY_RULES.md`. This includes:

1. **Data routing table** (lines 82-105): john_tasks for todos, john_agenda for events/reminders, john_notes for permanent data, john_vault, john_contacts, john_logbook
2. **Format rules** (unified renderer spec from approved draft): numbering, title, date, greeting, colors, overdue tag, description, links, recurring, tree branches, headers, confirmations. Copy verbatim from the spec's "Format Rules (Unified Renderer)" section.
3. **Context handling** (lines 64-69): 60-minute window, session continuity, pending-action buffer spec, semantic coalescing spec, "never ask what's obvious" rules
4. **Anti-hallucination rules** (lines 128-134): failed tool honesty, no data = say so, unclear VN = ask, venting ≠ action
5. **Reply/quote handling** (lines 107-126): reply anchor, remind vs reschedule, visual number mapping, reply to media, reply to sticker
6. **Spreadsheet format** (lines 291-309): Sheets column specs
7. **Daily briefing contract** (lines 327-348): john_briefing rules
8. **Link policy** (lines 343-348): never mutate stored URLs

Exclude from this file:
- ❌ Self-update procedures (lines 172-265)
- ❌ Deployment instructions (lines 244-264)
- ❌ Worker/delegation policy (lines 148-170)
- ❌ Skill management instructions (lines 228-231)
- ❌ Coding/review workflow (lines 192-209)

- [ ] **Step 2: Verify secretary rules are complete and no deployment/self-update content leaked**

```bash
grep -ciE 'deploy_host|OpenCode|delegate_task|john_workflow|skill_manage|skills_list|skill_view|worktree|SSH|systemd|commit.*push|force.push|revert' native/host/SECRETARY_RULES.md
# Expected: 0
```

- [ ] **Step 3: Commit**

```bash
git add native/host/SECRETARY_RULES.md
git commit -m "feat: extract SECRETARY_RULES.md from SOUL.md (Layer 2)"
```

---

### Task 3: Slim down SOUL.md to personality + secretary only

**Files:**
- Modify: `native/host/SOUL.md`
- Modify: `native/scripts/john_dashboard.mjs` (if path changes)
- Test: `npm test && python -m pytest native/tests/ -q`

**Interfaces:**
- Consumes: `native/host/PERSONALITY.md` (Task 1), `native/host/SECRETARY_RULES.md` (Task 2)
- Produces: slimmed `native/host/SOUL.md` containing only personality + secretary content (no operational bloat)

- [ ] **Step 1: Replace SOUL.md content**

Replace the entire content of `native/host/SOUL.md` with a concatenation of PERSONALITY.md and SECRETARY_RULES.md content. The file must contain:

```markdown
# John Mustard

[PERSONALITY.md content here]

---

[SECRETARY_RULES.md content here]
```

The operational content that was removed (self-update procedures, deployment instructions, worker/delegation policy, skill management, coding/review workflow) moves to a separate `native/host/OPERATIONAL.md` that is NOT loaded into the LLM system prompt. It is only referenced by specific tools/skills that need it.

- [ ] **Step 2: Create OPERATIONAL.md for removed content**

Create `native/host/OPERATIONAL.md` with the extracted operational instructions (self-update, deploy, worker delegation, skill management, coding workflow). This file is loaded only by `workflow.py`, `workflow_tool.py`, and `deploy_host.py` — not by the persona prompt pipeline.

- [ ] **Step 3: Run all tests**

```bash
npm test
python -m pytest native/tests/ -q
```

Both must pass. The slimmed SOUL.md should not break any test that reads it.

- [ ] **Step 4: Verify dashboard SOUL.md reader still works**

Check `native/scripts/john_dashboard.mjs` line 39 — it reads `home/SOUL.md`. The path is unchanged, so no modification needed. Verify the file is still read correctly.

- [ ] **Step 5: Commit**

```bash
git add native/host/SOUL.md native/host/OPERATIONAL.md
git commit -m "refactor: slim SOUL.md to personality+secretary, extract OPERATIONAL.md"
```

---

### Task 4: Implement FROZEN_FILES enforcement

**Files:**
- Create: `native/plugins/john/frozen.py`
- Create: `native/tests/test_frozen_files.py`
- Modify: `native/plugins/john/workflow_tool.py` (add frozen check)
- Test: `python -m pytest native/tests/test_frozen_files.py -v`

**Interfaces:**
- Consumes: nothing
- Produces: `frozen.is_frozen(path) -> bool`, `frozen.FROZEN_FILES -> set[str]`, `frozen.check_write_allowed(path) -> None` (raises `PermissionError` if frozen)

- [ ] **Step 1: Write failing tests**

```python
# native/tests/test_frozen_files.py
import unittest
from pathlib import Path

class FrozenFilesTests(unittest.TestCase):
    def test_personality_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/PERSONALITY.md'))
        self.assertTrue(is_frozen('/absolute/path/native/host/PERSONALITY.md'))

    def test_secretary_rules_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/SECRETARY_RULES.md'))

    def test_soul_md_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/SOUL.md'))

    def test_quick_lists_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/plugins/john/quick_lists.py'))

    def test_knowledge_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('knowledge/world/topic.md'))

    def test_playground_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('plugins/_playground/test/handler.js'))

    def test_skills_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('skills/internet-search/SKILL.md'))

    def test_check_write_raises_on_frozen(self):
        from john.frozen import check_write_allowed
        with self.assertRaises(PermissionError):
            check_write_allowed('native/host/PERSONALITY.md')

    def test_check_write_allows_non_frozen(self):
        from john.frozen import check_write_allowed
        check_write_allowed('knowledge/people/rafid.md')  # Should not raise
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
python -m pytest native/tests/test_frozen_files.py -v
# Expected: FAIL — module john.frozen not found
```

- [ ] **Step 3: Implement frozen.py**

```python
# native/plugins/john/frozen.py
"""FROZEN_FILES enforcement for self-update paths."""

from pathlib import PurePosixPath

FROZEN_PATTERNS = {
    'native/host/PERSONALITY.md',
    'native/host/SECRETARY_RULES.md',
    'native/host/SOUL.md',
    'native/plugins/john/quick_lists.py',
}


def _normalize(path):
    """Normalize path to forward-slash relative form for matching."""
    p = str(path).replace('\\', '/')
    # Strip absolute prefix up to and including repo root markers
    for marker in ('native/host/', 'native/plugins/'):
        idx = p.find(marker)
        if idx >= 0:
            return p[idx:]
    return p


def is_frozen(path):
    """Return True if the given path matches a frozen file."""
    normalized = _normalize(path)
    return normalized in FROZEN_PATTERNS


def check_write_allowed(path):
    """Raise PermissionError if path is a frozen file."""
    if is_frozen(path):
        raise PermissionError(
            f'File is frozen and cannot be modified by self-update: {path}'
        )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
python -m pytest native/tests/test_frozen_files.py -v
# Expected: all PASS
```

- [ ] **Step 5: Wire frozen check into workflow_tool.py**

In `native/plugins/john/workflow_tool.py`, add the frozen check before any file-write operation. Find where files are written and add:

```python
from .frozen import check_write_allowed
# Before any file write:
check_write_allowed(target_path)
```

- [ ] **Step 6: Run full test suite**

```bash
python -m pytest native/tests/ -q
npm test
```

- [ ] **Step 7: Commit**

```bash
git add native/plugins/john/frozen.py native/tests/test_frozen_files.py native/plugins/john/workflow_tool.py
git commit -m "feat: add FROZEN_FILES enforcement for self-update paths"
```

---

### Task 5: Unify the renderer (quick_lists.py)

**Files:**
- Modify: `native/plugins/john/quick_lists.py`
- Modify: `native/tests/test_quick_lists.py`
- Test: `python -m pytest native/tests/test_quick_lists.py -v`

**Interfaces:**
- Consumes: existing `quick_lists.py` API (card, section, list_display functions)
- Produces: same API surface but with unified renderer output matching the approved draft:
  - `_1._` italic numbering
  - Relative dates: `Hari ini`, `Besok`, `H-N` (no "Lusa")
  - Colors: 🔴 ≤0 days, 🟡 1 day, 🟢 2+ days, 🟠 no deadline
  - `[TERLEWAT]` tag for overdue
  - Description only when meaningful (no filler)
  - Links merged into description
  - Recurring always last branch
  - Time-based greeting + closing

- [ ] **Step 1: Read current test_quick_lists.py and understand existing assertions**

Read `native/tests/test_quick_lists.py` to understand what output format tests exist. Update assertions to match the new unified format.

- [ ] **Step 2: Update test assertions to match unified renderer spec**

Update existing test expectations and add new tests for:
- Relative date rendering: `Hari ini`, `Besok`, `H-2`, `H-5`, day names for same-week
- No "Lusa" appears in any output
- `[TERLEWAT]` tag on overdue items
- Color emoji assignment: 🔴/🟡/🟢/🟠
- Empty description omitted (no "no description" filler)
- Recurring info as last branch
- Greeting/closing in list headers
- Confirmation format: `Dicatat ✅`, `Beres ✅`, `Dihapus 🗑️`

- [ ] **Step 3: Run updated tests to verify they fail**

```bash
python -m pytest native/tests/test_quick_lists.py -v
# Expected: FAIL — old format doesn't match new assertions
```

- [ ] **Step 4: Implement unified renderer changes in quick_lists.py**

Modify `quick_lists.py` to produce the unified format. Key changes:

1. **Date formatter**: Replace absolute date format with relative dates.
   - Calculate days_diff from now (WIB timezone)
   - days_diff < 0: `Terlewat (D Mon YYYY HH:MM)`
   - days_diff == 0: `Hari ini (D Mon YYYY HH:MM)`
   - days_diff == 1: `Besok (D Mon YYYY HH:MM)`
   - days_diff 2-6 (same week): Day name `Jumat (D Mon YYYY HH:MM)` or `H-N`
   - days_diff >= 7: `H-N (D Mon YYYY HH:MM)`
   - No deadline: `Tanpa deadline`

2. **Color logic**: Replace existing color assignment.
   - 🔴 for days ≤ 0 (today or overdue)
   - 🟡 for days == 1 (tomorrow)
   - 🟢 for days >= 2
   - 🟠 for no deadline/no time set

3. **Overdue tag**: Add `[TERLEWAT]` prefix to title for items with days < 0.

4. **Description filter**: Only show description branch if content is non-empty and not a placeholder. Remove any "no description" filler text.

5. **Link merging**: Extract URLs from title field and render them as description branches instead of separate "Link Meet/Link Zoom" branches.

6. **Recurring**: If item has recurrence data, render `Berulang [harian/mingguan/bulanan/tahunan]` as the last `└──` branch.

7. **Greeting**: Add time-based greeting at top and closing at bottom of list displays. Morning (05-11): `_Selamat pagi!_`, Day (11-15): `_Selamat siang!_`, Afternoon (15-18): `_Selamat sore!_`, Evening (18-05): `_Selamat malam!_`. Closings vary: todo `_Semangat!_ 💪`, events `_Jangan sampai lupa!_ ⏰`.

8. **Headers**: Use spec headers: `🌄 _[To-Do List]_`, `🗓️ _[Daftar Acara & Agenda]_`, `⏰ _[Pengingat]_`, etc.

- [ ] **Step 5: Run tests to verify they pass**

```bash
python -m pytest native/tests/test_quick_lists.py -v
# Expected: all PASS
```

- [ ] **Step 6: Run full test suite for regressions**

```bash
python -m pytest native/tests/ -q
npm test
```

- [ ] **Step 7: Commit**

```bash
git add native/plugins/john/quick_lists.py native/tests/test_quick_lists.py
git commit -m "feat: unified renderer with hybrid Python/Node.js format"
```

---

### Task 6: Update Node.js formatters to match unified renderer

**Files:**
- Modify: `src/db.js` (formatTodoList, formatAcaraList, formatPengingatList functions)
- Modify: `src/commands.js` (fast command output)
- Test: `npm test`

**Interfaces:**
- Consumes: unified renderer spec from Task 5
- Produces: Node.js formatters that produce identical output to the Python unified renderer

- [ ] **Step 1: Read db.js format functions**

Read the `formatTodoList`, `formatAcaraList`, `formatPengingatList` functions in `src/db.js`. Identify all formatting differences from the unified spec.

- [ ] **Step 2: Update db.test.js with unified format assertions**

Update existing test assertions in `tests/db.test.js` to expect the unified format: italic numbering, relative dates, color emojis, no "Lusa", `[TERLEWAT]` for overdue, etc.

- [ ] **Step 3: Implement unified format in db.js**

Apply the same formatting rules as the Python renderer:
- Relative date function matching Python's logic
- Color emoji assignment
- `[TERLEWAT]` overdue tag
- Description filtering (omit empty)
- Link merging into description
- Greeting/closing
- Same headers

- [ ] **Step 4: Update commands.js if it has inline formatting**

Check `src/commands.js` for any inline list formatting that bypasses `db.js` formatters. Update to use the shared format.

- [ ] **Step 5: Run tests**

```bash
npm test
```

- [ ] **Step 6: Commit**

```bash
git add src/db.js src/commands.js tests/db.test.js
git commit -m "feat: unify Node.js formatters to match Python renderer"
```

---

### Task 7: Create knowledge/ directory and migration script

**Files:**
- Create: `knowledge/people/.gitkeep`
- Create: `knowledge/facts/.gitkeep`
- Create: `knowledge/preferences/.gitkeep`
- Create: `knowledge/tools/inventory.md`
- Create: `knowledge/world/.gitkeep`
- Create: `knowledge/learned/.gitkeep`
- Create: `scripts/migrate_knowledge.py`
- Test: `python scripts/migrate_knowledge.py --dry-run`

**Interfaces:**
- Consumes: SQLite database (john_notes, john_contacts tables)
- Produces: `knowledge/` markdown tree with all SQLite data mirrored, `knowledge/tools/inventory.md` with tool catalog

- [ ] **Step 1: Create knowledge/ directory structure**

```bash
mkdir -p knowledge/{people,facts,preferences,tools,world,learned}
touch knowledge/{people,facts,preferences,world,learned}/.gitkeep
```

- [ ] **Step 2: Create initial tools/inventory.md**

```markdown
# Tool Inventory

Auto-generated from plugin registrations and fast commands.

## Native Tools (john plugin)
- john_tasks — Persistent personal tasks with deadlines
- john_agenda — Personal secretary agenda: events and reminders
- john_notes — Persistent notes (key-value store)
- john_contacts — Contact directory
- john_vault — Document storage
- john_logbook — Photo logbook with Sheets sync
- john_tag_members — Tag/mention group members
- john_briefing — Daily briefing management
- john_runtime — Runtime inspection

## Fast Commands (src/commands.js)
- #todo / #tugas — Quick todo management
- #acara — Quick event management
- #pengingat — Quick reminder management
- #catatan — Quick notes access
- #vault — Quick vault access
- #kontak — Quick contacts access

## MCP Tools
(Auto-populated at startup from connected MCP servers)
```

- [ ] **Step 3: Write migration script**

Create `scripts/migrate_knowledge.py` that:
1. Opens the John SQLite database (path from env `JOHN_DB_PATH` or arg)
2. Reads all rows from `contacts` → creates `knowledge/people/{name}.md` for each contact with name, phone, role, relationship
3. Reads all rows from `notes` → creates `knowledge/facts/{key}.md` for each note with key as filename, content as body
4. Supports `--dry-run` flag (print what would be created without writing)
5. Supports `--db-path` argument

```python
#!/usr/bin/env python3
"""Migrate john_notes and john_contacts SQLite data to knowledge/ markdown."""

import argparse
import os
import re
import sqlite3
from pathlib import Path

def sanitize_filename(name):
    """Convert a name/key to a safe filename."""
    name = re.sub(r'[^\w\s-]', '', str(name).lower().strip())
    return re.sub(r'[\s]+', '_', name) or 'unnamed'

def migrate_contacts(cursor, knowledge_dir, dry_run=False):
    """Migrate contacts table to knowledge/people/*.md."""
    rows = cursor.execute(
        'SELECT name, phone, role, relationship FROM contacts'
    ).fetchall()
    people_dir = knowledge_dir / 'people'
    for name, phone, role, relationship in rows:
        if not name:
            continue
        filename = sanitize_filename(name) + '.md'
        content = f'# {name}\n\n'
        if phone:
            content += f'- Phone: {phone}\n'
        if role:
            content += f'- Role: {role}\n'
        if relationship:
            content += f'- Relationship: {relationship}\n'
        path = people_dir / filename
        if dry_run:
            print(f'  Would create: {path}')
        else:
            path.write_text(content, encoding='utf-8')
            print(f'  Created: {path}')

def migrate_notes(cursor, knowledge_dir, dry_run=False):
    """Migrate notes table to knowledge/facts/*.md."""
    rows = cursor.execute(
        'SELECT DISTINCT key, content FROM notes WHERE chat_id IS NOT NULL'
    ).fetchall()
    facts_dir = knowledge_dir / 'facts'
    for key, content in rows:
        if not key:
            continue
        filename = sanitize_filename(key) + '.md'
        md_content = f'# {key}\n\n{content or ""}\n'
        path = facts_dir / filename
        if dry_run:
            print(f'  Would create: {path}')
        else:
            path.write_text(md_content, encoding='utf-8')
            print(f'  Created: {path}')

def main():
    parser = argparse.ArgumentParser(description='Migrate SQLite to knowledge/')
    parser.add_argument('--db-path', default=os.environ.get('JOHN_DB_PATH', ''),
                        help='Path to John SQLite database')
    parser.add_argument('--dry-run', action='store_true',
                        help='Print what would be created without writing')
    args = parser.parse_args()

    if not args.db_path:
        print('Error: --db-path or JOHN_DB_PATH required')
        return 1

    knowledge_dir = Path(__file__).resolve().parents[1] / 'knowledge'
    knowledge_dir.mkdir(exist_ok=True)
    for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned'):
        (knowledge_dir / sub).mkdir(exist_ok=True)

    conn = sqlite3.connect(args.db_path)
    try:
        cursor = conn.cursor()
        print('Migrating contacts → knowledge/people/')
        migrate_contacts(cursor, knowledge_dir, args.dry_run)
        print('Migrating notes → knowledge/facts/')
        migrate_notes(cursor, knowledge_dir, args.dry_run)
    finally:
        conn.close()

    print('Done.' if not args.dry_run else 'Dry run complete.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
```

- [ ] **Step 4: Commit**

```bash
git add knowledge/ scripts/migrate_knowledge.py
git commit -m "feat: knowledge directory structure and migration script"
```

---

### Task 8: Implement knowledge loading in persona.py

**Files:**
- Create: `native/plugins/john/knowledge.py`
- Create: `native/tests/test_knowledge.py`
- Modify: `native/plugins/john/persona.py` (add knowledge to channel_prompt)
- Test: `python -m pytest native/tests/test_knowledge.py -v`

**Interfaces:**
- Consumes: `knowledge/` directory tree, sender identity from `persona.py`
- Produces: `knowledge.load_context(sender_name, topic_hints) -> str` — returns markdown string of relevant knowledge files for LLM context injection

- [ ] **Step 1: Write failing tests**

```python
# native/tests/test_knowledge.py
import unittest
import tempfile
from pathlib import Path

class KnowledgeLoadingTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.knowledge = Path(self.tmpdir) / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned'):
            (self.knowledge / sub).mkdir(parents=True)

    def test_loads_sender_people_file(self):
        (self.knowledge / 'people' / 'rafid.md').write_text('# Rafid\n- Owner\n')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('Rafid', ctx)
        self.assertIn('Owner', ctx)

    def test_loads_inventory(self):
        (self.knowledge / 'tools' / 'inventory.md').write_text('# Tools\n- john_tasks\n')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('john_tasks', ctx)

    def test_loads_preferences(self):
        (self.knowledge / 'preferences' / 'rafid_comm.md').write_text('gw/lu style\n')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('gw/lu style', ctx)

    def test_keyword_search_facts(self):
        (self.knowledge / 'facts' / 'jadwal_kuliah.md').write_text('# Jadwal\nSenin Fisika\n')
        (self.knowledge / 'facts' / 'rekening.md').write_text('# Rekening\nBCA 123\n')
        from john.knowledge import load_context
        ctx = load_context('rafid', topic_hints=['kuliah', 'jadwal'],
                          knowledge_root=self.knowledge)
        self.assertIn('Fisika', ctx)
        self.assertNotIn('BCA', ctx)

    def test_missing_sender_file_no_error(self):
        from john.knowledge import load_context
        ctx = load_context('unknown_person', knowledge_root=self.knowledge)
        self.assertIsInstance(ctx, str)

    def test_total_context_within_budget(self):
        # Each file 500 chars, budget should cap total
        for i in range(20):
            (self.knowledge / 'facts' / f'fact_{i}.md').write_text('x' * 500)
        from john.knowledge import load_context
        ctx = load_context('rafid', topic_hints=[f'fact_{i}' for i in range(20)],
                          knowledge_root=self.knowledge)
        self.assertLess(len(ctx), 15000)  # ~5000 tokens ≈ ~15000 chars
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
python -m pytest native/tests/test_knowledge.py -v
# Expected: FAIL — module john.knowledge not found
```

- [ ] **Step 3: Implement knowledge.py**

```python
# native/plugins/john/knowledge.py
"""Knowledge base loader with keyword search for LLM context injection."""

from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[3] / 'knowledge'
MAX_CONTEXT_CHARS = 12000  # ~4000 tokens budget for knowledge

def _read_safe(path, max_chars=3000):
    """Read file content, truncated to max_chars."""
    try:
        text = path.read_text(encoding='utf-8')
        return text[:max_chars] if len(text) > max_chars else text
    except OSError:
        return ''

def _keyword_match(filename, hints):
    """Check if filename matches any topic hints."""
    name = filename.lower().replace('.md', '').replace('_', ' ')
    return any(hint.lower() in name for hint in hints)

def load_context(sender_name, topic_hints=None, *, knowledge_root=None):
    """Load relevant knowledge files into a context string.

    Always loaded: people/{sender}.md, preferences/{sender}_comm.md,
    tools/inventory.md.
    On-demand: facts/ entries matching topic_hints keywords.
    """
    root = Path(knowledge_root) if knowledge_root else DEFAULT_ROOT
    if not root.is_dir():
        return ''

    parts = []
    total = 0

    def _add(label, content):
        nonlocal total
        if content and total + len(content) < MAX_CONTEXT_CHARS:
            parts.append(f'[{label}]\n{content}')
            total += len(content)

    # Always loaded
    sender_key = sender_name.lower().strip() if sender_name else ''
    if sender_key:
        _add('PENGIRIM', _read_safe(root / 'people' / f'{sender_key}.md'))
        _add('PREFERENSI', _read_safe(root / 'preferences' / f'{sender_key}_comm.md'))

    _add('TOOL INVENTORY', _read_safe(root / 'tools' / 'inventory.md'))

    # On-demand: facts matching topic hints
    if topic_hints:
        facts_dir = root / 'facts'
        if facts_dir.is_dir():
            for f in sorted(facts_dir.iterdir()):
                if f.suffix == '.md' and _keyword_match(f.name, topic_hints):
                    _add(f'FAKTA: {f.stem}', _read_safe(f))

    # On-demand: world knowledge matching topic hints
    if topic_hints:
        world_dir = root / 'world'
        if world_dir.is_dir():
            for f in sorted(world_dir.iterdir()):
                if f.suffix == '.md' and _keyword_match(f.name, topic_hints):
                    _add(f'WORLD: {f.stem}', _read_safe(f))

    return '\n\n'.join(parts)
```

- [ ] **Step 4: Run tests**

```bash
python -m pytest native/tests/test_knowledge.py -v
# Expected: all PASS
```

- [ ] **Step 5: Wire knowledge loading into persona.py**

In `native/plugins/john/persona.py`, modify `speaker_prompt()` to append knowledge context to the returned prompt. After line 145 (the return statement), extend the returned string:

```python
from .knowledge import load_context

# After building the speaker context data dict...
knowledge_ctx = load_context(
    sender_name=name or sender_key,
    topic_hints=_extract_topic_hints(event.text),
    knowledge_root=Path(read_config('JOHN_KNOWLEDGE_ROOT', '')) or None
)
if knowledge_ctx:
    # Append to the returned speaker prompt
    result += '\n\n[KNOWLEDGE BASE]\n' + knowledge_ctx
```

Add helper `_extract_topic_hints(text)` that extracts potential topic keywords from the user's message text (simple word tokenization, filter stop words, return top 5 keywords).

- [ ] **Step 6: Run full test suite**

```bash
python -m pytest native/tests/ -q
npm test
```

- [ ] **Step 7: Commit**

```bash
git add native/plugins/john/knowledge.py native/tests/test_knowledge.py native/plugins/john/persona.py
git commit -m "feat: knowledge base loading with keyword search (Layer 3)"
```

---

### Task 8b: Auto-learning write-back hooks

**Files:**
- Create: `native/plugins/john/learning.py`
- Create: `native/tests/test_learning.py`
- Modify: `native/plugins/john/inbound.py` (call learning hook on post-turn)
- Test: `python -m pytest native/tests/test_learning.py -v`

**Interfaces:**
- Consumes: `knowledge/` tree from Task 7, `load_context()` conventions from Task 8
- Produces: `learning.record_preference(sender, note) -> Path`,
  `learning.record_world(topic, note) -> Path`,
  `learning.record_correction(sender, pattern) -> Path`,
  `learning.apply_hook(event, reply_text) -> list[str]` (paths written)

Loading without writing back means John never learns. Spec learning rules:
communication preferences ✅ auto, corrections ✅ auto, world knowledge ✅ auto.
Factual personal data and people info stay ❌ explicit (never auto-written here).

- [ ] **Step 1: Write failing tests**

```python
# native/tests/test_learning.py
import unittest, tempfile
from pathlib import Path

class LearningTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / 'knowledge'
        for sub in ('people','facts','preferences','tools','world','learned'):
            (self.root / sub).mkdir(parents=True)

    def test_record_preference_appends(self):
        from john.learning import record_preference
        p = record_preference('rafid', 'lebih suka jawaban singkat', knowledge_root=self.root)
        self.assertTrue(p.is_file())
        self.assertIn('singkat', p.read_text(encoding='utf-8'))

    def test_record_world_and_correction(self):
        from john.learning import record_world, record_correction
        self.assertTrue(record_world('firecrawl', 'API key di env', knowledge_root=self.root).is_file())
        self.assertTrue(record_correction('rafid', 'bukan gitu, pakai gw/lu', knowledge_root=self.root).is_file())

    def test_explicit_only_categories_are_not_auto_written(self):
        from john.learning import AUTO_WRITE_CATEGORIES
        self.assertNotIn('facts', AUTO_WRITE_CATEGORIES)
        self.assertNotIn('people', AUTO_WRITE_CATEGORIES)

    def test_writes_are_idempotent_per_note(self):
        from john.learning import record_preference
        first = record_preference('rafid', 'sama', knowledge_root=self.root)
        record_preference('rafid', 'sama', knowledge_root=self.root)
        self.assertEqual(first.read_text(encoding='utf-8').count('sama'), 1)
```

- [ ] **Step 2: Run tests to verify they fail** (module missing)

- [ ] **Step 3: Implement `learning.py`**

Append-only markdown notes with a `- [YYYY-MM-DD HH:MM WIB]` bullet. Deduplicate
identical bullets. Never write to `people/` or `facts/`. Reject paths escaping
`knowledge_root`.

- [ ] **Step 4: Wire hook into inbound.py** behind config flag
  `JOHN_LEARNING_ENABLED` (default off) so live behaviour is opt-in.

- [ ] **Step 5: Run `python -m pytest native/tests/test_learning.py -v` + `npm test`**

- [ ] **Step 6: Commit**

```bash
git add native/plugins/john/learning.py native/tests/test_learning.py native/plugins/john/inbound.py
git commit -m "feat: knowledge auto-learning write-back hooks (Layer 3)"
```

---

### Task 9: Implement pending-action buffer for context continuity

**Files:**
- Modify: `src/queue.js` (add semantic coalescing)
- Create: `native/tests/test_pending_action.py`
- Modify: `native/plugins/john/inbound.py` (add pending-action detection)
- Test: `npm test && python -m pytest native/tests/test_pending_action.py -v`

**Interfaces:**
- Consumes: existing `createDebounceQueue` in `src/queue.js`, `pre_gateway_dispatch` in `inbound.py`
- Produces: semantic coalescing logic that treats short fragment messages after a clarifying question as continuations, not new intents

- [ ] **Step 1: Understand current queue behavior**

Read `src/queue.js` fully. The current `createDebounceQueue` coalesces messages within `delayMs` (1000ms). Messages arriving after the debounce window are treated as separate turns.

- [ ] **Step 2: Add semantic coalescing test to queue.js**

Add test in `tests/queue.test.js`:
- Send "tambahin ke todo" → handler fires, responds with question
- Send "beli ayam" 2 seconds later (after debounce) → handler should receive both messages as continuation context, not ask "what note?"

- [ ] **Step 3: Implement semantic coalescing in queue.js**

Add a `pendingAction` state to the queue that tracks when the last handler response ended with a clarifying question. When a new message arrives within the session window (60 min) and:
- Message length < 100 chars
- No command prefix (`#`, `/`)
- Previous turn had a pending question flag

Then prepend the pending context to the new message before dispatching to the handler.

- [ ] **Step 4: Add pending-action detection in inbound.py**

In `pre_gateway_dispatch`, check if the previous turn's response asked a clarifying question. If so, and the current message is a short fragment, inject the pending context into `event.channel_prompt`.

- [ ] **Step 5: Write Python tests for pending-action**

```python
# native/tests/test_pending_action.py
import unittest

class PendingActionTests(unittest.TestCase):
    def test_short_fragment_after_question_is_continuation(self):
        """'beli ayam' after 'tambahin ke todo' should be treated as todo content."""
        from john.inbound import is_continuation_fragment
        self.assertTrue(is_continuation_fragment(
            current_text='beli ayam',
            previous_ended_with_question=True
        ))

    def test_long_message_is_new_intent(self):
        """Long message should not be treated as continuation."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='a' * 150,
            previous_ended_with_question=True
        ))

    def test_command_prefix_is_new_intent(self):
        """Commands are always new intents."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='#todo beli ayam',
            previous_ended_with_question=True
        ))

    def test_no_pending_question_is_new_intent(self):
        """Without pending question, treat as new intent."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='beli ayam',
            previous_ended_with_question=False
        ))
```

- [ ] **Step 6: Run all tests**

```bash
npm test
python -m pytest native/tests/test_pending_action.py -v
python -m pytest native/tests/ -q
```

- [ ] **Step 7: Commit**

```bash
git add src/queue.js tests/queue.test.js native/plugins/john/inbound.py native/tests/test_pending_action.py
git commit -m "feat: semantic coalescing and pending-action buffer (context fix)"
```

---

### Task 10: Create plugin manifest system and playground

**Files:**
- Create: `plugins/_playground/_inventory.md`
- Create: `plugins/_playground/.gitkeep`
- Modify: `native/plugins/john/schemas.py` (add plugin-aware tool descriptions)
- Test: `python -m pytest native/tests/ -q`

**Interfaces:**
- Consumes: existing plugin files in `native/plugins/john/`
- Produces: `plugins/` directory structure with `_playground/` sandbox, `_inventory.md` template

- [ ] **Step 1: Create plugins/ directory and playground**

```bash
mkdir -p plugins/_playground
```

- [ ] **Step 2: Create _inventory.md template**

```markdown
# John's Playground

Plugins created by John via WhatsApp. Owner can promote to official.

## Active Plugins

(none yet)

## Rules
- Each plugin has plugin.yaml, handler.js/.py, README.md
- Author: john, promoted: false
- Cannot modify PERSONALITY.md, SECRETARY_RULES.md, SOUL.md, quick_lists.py
```

- [ ] **Step 3: Run tests to verify nothing broke**

```bash
python -m pytest native/tests/ -q
npm test
```

- [ ] **Step 4: Commit**

```bash
git add plugins/
git commit -m "feat: plugin directory structure with playground (Layers 4-5)"
```

---

### Task 10b: Refactor existing native plugins into plugins/ with manifests

**Files:**
- Create: `plugins/logbook/plugin.yaml`, `plugins/logbook/README.md`
- Create: `plugins/vault/plugin.yaml`, `plugins/vault/README.md`
- Create: `plugins/google-sheets/plugin.yaml`, `plugins/google-sheets/README.md`
- Create: `plugins/firecrawl/plugin.yaml`, `plugins/firecrawl/README.md`
- Create: `native/tests/test_plugin_manifests.py`
- Test: `python -m pytest native/tests/test_plugin_manifests.py -v`

**Interfaces:**
- Consumes: existing `native/plugins/john/{logbook,vault,sheets}.py`, `native/firecrawl-ui`
- Produces: manifest-first plugin catalogue in `plugins/` that declares the
  existing native tools without moving code (code stays in `native/plugins/john`
  because Hermes discovers Python plugins by package path). Manifests are the
  inventory source for `knowledge/tools/inventory.md`.

**Rationale:** Moving `.py` files out of `native/plugins/john` would break
Hermes plugin discovery (`plugin.yaml` registers the `john` package). So the
refactor is manifest + README + declared tool surface, not a file move. The
spec's intent (one plugin catalogue) is preserved without a runtime regression.

- [ ] **Step 1: Write failing manifest tests** — every directory under
  `plugins/` (except `_playground`) must have `plugin.yaml` with
  `name`, `version`, `description`, `author`, `tools`, `permissions`,
  `frozen`; `frozen` must be `true` for official plugins; `tools[].name`
  must exist in `native/plugins/john/plugin.yaml` or `src/commands.js`.
- [ ] **Step 2: Run tests, expect FAIL (no manifests)**
- [ ] **Step 3: Create the four manifests + READMEs**
- [ ] **Step 4: Run tests, expect PASS**
- [ ] **Step 5: Commit**

```bash
git add plugins native/tests/test_plugin_manifests.py
git commit -m "refactor: declare native plugins as manifest-first plugins/ entries"
```

---

### Task 11: Lock down self-update and final verification

**Files:**
- Modify: `native/plugins/john/workflow.py` (add frozen check)
- Modify: `skills/john-self-update/SKILL.md` (add frozen-files warning)
- Test: full test suite

**Interfaces:**
- Consumes: `frozen.check_write_allowed()` from Task 4
- Produces: all self-update paths check FROZEN_FILES before writing

- [ ] **Step 1: Add frozen check to workflow.py**

Find all file-write operations in `workflow.py` and add `check_write_allowed(path)` before each one. Import from `frozen.py`.

- [ ] **Step 2: Update john-self-update skill**

Add to `skills/john-self-update/SKILL.md`:

```markdown
## Frozen Files (NEVER modify)

The following files are frozen and cannot be modified through any self-update path:
- native/host/PERSONALITY.md — John's personality (Layer 1)
- native/host/SECRETARY_RULES.md — Secretary behavioral contract (Layer 2)
- native/host/SOUL.md — Combined personality + secretary (upstream entry point)
- native/plugins/john/quick_lists.py — Deterministic renderer

Attempting to write to these files will raise PermissionError.
Self-update scope is limited to: knowledge/, plugins/_playground/, skills/.
```

- [ ] **Step 3: Verify OPERATIONAL.md is not in LLM context**

Grep persona.py and inbound.py for any reference to `OPERATIONAL.md`. It should NOT be loaded into the system prompt. Only workflow_tool.py and deploy_host.py should reference it.

```bash
grep -r 'OPERATIONAL' native/plugins/john/ --include='*.py' | grep -v workflow | grep -v deploy
# Expected: no output
```

- [ ] **Step 4: Run full test suite**

```bash
npm test
python -m pytest native/tests/ -q
```

Both must pass with zero failures.

- [ ] **Step 5: Final diff review**

```bash
git diff --stat HEAD~11  # Review all changes across all tasks
```

Verify:
- SOUL.md is slimmed (personality + secretary only, no operational bloat)
- PERSONALITY.md exists and is frozen
- SECRETARY_RULES.md exists and is frozen
- OPERATIONAL.md exists but is NOT in LLM context
- knowledge/ directory exists with subdirectories
- plugins/_playground/ exists with _inventory.md
- quick_lists.py produces unified format
- db.js produces unified format
- frozen.py enforces write protection
- All self-update paths check frozen files

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "feat: lock down frozen files in all self-update paths (Phase 5)"
```

---

## Execution Summary

| Task | Phase | Description | Risk |
|------|-------|-------------|------|
| 1 | Phase 1 | Extract PERSONALITY.md | Low |
| 2 | Phase 1 | Extract SECRETARY_RULES.md | Low |
| 3 | Phase 1 | Slim SOUL.md + create OPERATIONAL.md | Medium |
| 4 | Phase 1 | FROZEN_FILES enforcement | Low |
| 5 | Phase 2 | Unify Python renderer | Medium |
| 6 | Phase 2 | Unify Node.js renderer | Medium |
| 7 | Phase 3 | Knowledge directory + migration | Low |
| 8 | Phase 3 | Knowledge loading in persona.py | Medium |
| 8b | Phase 3 | Auto-learning write-back hooks | Medium |
| 9 | Phase 4 | Pending-action buffer + coalescing | High |
| 10 | Phase 4 | Plugin manifest + playground | Low |
| 10b | Phase 3 | Refactor native plugins into plugins/ | Medium |
| 11 | Phase 5 | Lock down + final verification | Low |

**Total estimated tasks:** 13
**Critical path:** Tasks 1→2→3 (sequential), then 4-11 can partially parallelize.
**Highest risk:** Task 9 (context fix) — touches queue and inbound pipeline.
