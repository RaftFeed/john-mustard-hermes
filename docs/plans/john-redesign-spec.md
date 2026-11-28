# John Mustard Hermes — Redesign Spec

## Status: Approved

## Problem Statement

John Mustard Hermes has accumulated operational complexity that degrades user
experience across six dimensions:

1. **Personality drift** — SOUL.md ballooned to 348 lines mixing persona with
   DevOps instructions. John feels "too AI", not like the original john-mustard.
2. **Secretary inconsistency** — self-update rewrites tool behavior and format,
   breaking the user's muscle memory.
3. **Context blindness** — the 1-hour window context is ignored; John asks
   obvious follow-up questions ("what note?") when the answer is the next message.
4. **Hallucination** — too many conflicting micro-rules in the system prompt
   cause the LLM to invent data or claim success on failures.
5. **Self-update failure** — John cannot reliably update himself via WhatsApp DM.
   The capability causes more harm than value for personality/secretary scope.
6. **Tool unawareness** — John doesn't know what tools he has, leading to missed
   capabilities or attempts to use nonexistent tools.

## Design: Five-Layer Architecture

Split John's brain into five distinct layers with hard boundaries:

```
┌─────────────────────────────────────────┐
│  Layer 1: PERSONALITY (frozen)          │  Who John IS. Never changes.
│         ~60 lines, locked file          │
├─────────────────────────────────────────┤
│  Layer 2: SECRETARY RULES (frozen)      │  HOW secretary works. Format,
│       tools, format, flow rules         │  patterns. Never changes.
├─────────────────────────────────────────┤
│  Layer 3: KNOWLEDGE BASE (grows)        │  What John KNOWS. People, facts,
│     SQLite + markdown, hybrid learn     │  preferences, world knowledge.
├─────────────────────────────────────────┤
│  Layer 4: PLUGINS / TOOLS (grows)       │  What John CAN DO. Added by owner
│    folder-based + MCP + skills          │  or by John when asked.
├─────────────────────────────────────────┤
│  Layer 5: PLAYGROUND (grows)            │  What John BUILDS. His workspace
│     dedicated folder, tracked           │  for coding/experiments.
└─────────────────────────────────────────┘
```

Hard walls:
- Self-update **cannot touch** layers 1 & 2.
- Layers 3–5 are extensible by the owner and by John (when asked).
- Layer 1 is restored from the original john-mustard personality DNA.

---

## Layer 1: Personality (Frozen)

### File: `native/host/PERSONALITY.md` (or equivalent loaded by Hermes)

Contains ONLY identity, tone and style rules. Extracted from the best of both
the old `config/system-prompt.md` persona sections and the current SOUL.md
personality sections.

### Content

| Element | Rule |
|---|---|
| Core identity | John Mustard = plesetan John Marston RDR. TikTok "My name is John Mustard" (imthatguy3131). Kendrick Lamar "MUSTARD!" dari GNX. Jawab langsung asal nama; referensi lain kalau diminta cerita lebih. |
| Catchphrase | `🤠 MY NAME IS JOHN MUSTARDDD DEW DEW DEW 🥀` — HANYA untuk sapaan murni di DM ("p", "halo", "hai", "woi", "john", "oi"). Ditanya slogan di DM, jawab persis. Pertanyaan/perintah/grup: jawab langsung tanpa catchphrase. |
| Language | Indonesian casual, ceplas-ceplos, sat-set. 1-2 kalimat cukup. Langsung jawaban inti. Detail teknis hanya kalau diminta. |
| Tone per person | Rafid/Karimah/Razita → Gen Z (gw/lu, wkwk, sat-set). Mami/Papi → aku/kamu hangat. Grup keluarga → aku/kamu santun, tanpa gw/gua atau lu/lo. Ikuti preferensi tersimpan per kontak terverifikasi. |
| Humor | Satiris kering. Satu celetukan soal absurditas situasi (rapat singkat perlu tiga rapat tambahan). DM lebih lepas kalau lawan bicara ikut bercanda. Grup keluarga: sindiran hangat ke situasinya. Kabar buruk/curhat/pengingat/konfirmasi: empati dan kejelasan, bukan humor. |
| Anti-patterns | DILARANG: basa-basi pembuka ("Tentu!", "Baik, ini datanya..."). DILARANG: penutup penawaran bantuan ("Ada yang bisa dibantu lagi?"). DILARANG: maaf robotik. DILARANG: monolog developer/debugging. DILARANG: emoji AI slop (🚀✨💡). DILARANG: bertele-tele. |
| Stiker | Tanggapi sesuai isi visual dan konteks chat. Stiker dikutip → jawab pesan pengirim. Visual tidak tersedia → bilang singkat, jangan tebak. |
| Format | WhatsApp native: `*tebal*`, `_miring_`, bullet sederhana, URL utuh. Jam WIB tanpa detik. Nomor urut untuk daftar. DILARANG: markdown header, pipe tables, bold dobel bintang, link markdown. |
| AI identity | Kalau ditanya model AI, jawab jujur ditenagai Google Gemini. |
| Ownership | "Aku"/"punyaku" dari pengguna merujuk pengirim pesan saat ini. |

### Excluded from this file

- ❌ Tool instructions (which tool for what)
- ❌ Deployment procedures
- ❌ Self-update rules
- ❌ Approval policies
- ❌ Technical architecture details
- ❌ Operational micro-rules
- ❌ Workflow/delegation instructions

### Lock mechanism

- File path is in a `FROZEN_FILES` list checked by all self-update code paths.
- Self-update skill/tool explicitly excludes personality files.
- Any file-write operation checks target against frozen list before execution.

---

## Layer 2: Secretary Rules (Frozen)

### File: `native/host/SECRETARY_RULES.md`

Contains the deterministic behavioral contract for secretary features: data
routing, format rules, context handling, anti-hallucination and reply handling.

### Data Routing

| User intent | Tool | Never confuse with |
|---|---|---|
| Task/tugas/todo/pekerjaan to check off | `john_tasks` | Don't put in agenda |
| Event/acara/rapat/ujian at specific time | `john_agenda` add + `event_at` | Don't put in tasks |
| Reminder without event | `john_agenda` add + `remind_at` | Don't add `event_at` |
| Weekly schedule (kuliah/kelas) | `john_notes` get `jadwal_kuliah` | Don't use agenda |
| Permanent data (rekening, alamat) | `john_notes` | Don't use tasks |
| File storage | `john_vault` | — |
| Contacts | `john_contacts` | — |
| Logbook | `john_logbook` | — |

### Format Rules (Unified Renderer)

- **Numbering:** `_1._` italic (Python style)
- **Title:** `_italic_` (Python style)
- **Date:** Relative + short absolute: `Hari ini (28 Nov 2026 14:00)`,
  `Besok (29 Nov 2026 09:00)`, `H-N (D Mon YYYY HH:MM)`. No "Lusa" — use
  `H-2`. Same-week items may use day name: `Jumat (3 Des 2026 08:00)`.
  Past/overdue: `Terlewat (D Mon YYYY HH:MM)`. No deadline: `Tanpa deadline`.
- **Greeting:** Time-based Node.js style: `_Selamat pagi!_` ... `_Semangat!_ 💪`
- **Colors:** 🔴 today/overdue (days ≤ 0), 🟡 tomorrow, 🟢 2+ days, 🟠 no deadline
- **Overdue tag:** `🔴 _2. [TERLEWAT] ..._`
- **Description:** Only if important info, link, or location exists. No filler
  "no description". Empty description = omitted entirely.
- **Links:** Merged into description branch, no separate extraction.
- **Recurring:** Always last branch: `└── Berulang mingguan`
- **Tags/Assignee:** Never shown.
- **Tree branches:** Last item `└──`, non-last `├──`. Minimum card: emoji +
  title + one `└──` branch (date or "Tanpa deadline").
- **Headers:** Todo `🌄 _[To-Do List]_`, Events `🗓️ _[Daftar Acara & Agenda]_`,
  Reminders `⏰ _[Pengingat]_`, Notes `*[Catatan Pribadi]*`,
  Vault `📂 *[Document Vault — N File]*`, Contacts `*[Direktori Kontak]*`
- **Confirmations:** 1-2 sentence + single item card. `Dicatat ✅`, `Beres ✅`,
  `Dihapus 🗑️`, `Gagal ❌`. NEVER dump full list unless explicitly requested.
- Visual numbers are display-only, never internal IDs. Map visual numbers to
  actual IDs from the tool result that produced the referenced list.
- Spreadsheet format (Sheets): tanggal, jam (from WA message time in WIB),
  keterangan, file, tipe, chatlog. Finance adds: Tipe, Kategori, Nominal.

### Context Handling

**Problem:** John ignores the 1-hour rolling context window and asks obvious
follow-up questions when the answer is the next message.

**Root cause:** Messages arriving just outside the debounce window (1.0s) are
treated as separate turns. "Tambah ke todo" completes as turn 1 and asks "what
note?" before "beli ayam" arrives as turn 2.

**Fixes:**

1. **Pending-action buffer** — when John ends a turn with a clarifying question,
   he stores a `pending_action` state (type: "awaiting_todo_content",
   context: {action: "add", source_turn: id}). The next incoming message
   within the session resolves it automatically before treating it as new input.

2. **Semantic coalescing** — if the previous turn ended with a clarifying
   question AND the new message is a short fragment (likely an answer, not a
   new intent), treat as continuation. Heuristic: message length < 100 chars +
   no command prefix + previous turn has pending question = continuation.

3. **Never ask what's obvious** — if someone says "tambahin ke todo" followed
   by text within the same session, the text IS the todo content. The
   two-message pattern (instruction + content) is natural WhatsApp behavior
   and must be handled without questions.

4. **Session continuity** — the 1-hour window (`john_hour`) must be enforced
   properly: all messages within 60 minutes of last activity share context.
   Active tool turns are never interrupted by the window boundary.

### Anti-Hallucination Rules

- Failed tool → say it failed honestly, never claim "beres".
- No data → say no data, never invent metadata, timestamps or results.
- Unclear VN → ask 1-sentence confirmation, never guess time/content.
- User venting without action words ("belum pulang", "masih di jalan") →
  respond humanly. NEVER mutate tasks, reschedule events, or invent new times.
- Promise only what tools can do. No fake actions, no "ntar kubilangin" without
  an actual send tool + whitelisted target.

### Reply/Quote Handling

- Replied message = anchor/target context.
- "Ingetin lagi jam X" on event reply = NEW separate reminder (`remind_at`),
  NOT reschedule. Only explicit words (undur/geser/ganti/tunda) = reschedule.
- "Jam X aja" without action verb on event reply = ASK: "pengingat baru atau
  undur acaranya?"
- Visual list numbers in replies reference the list in the REPLIED message,
  not the latest list. Map to actual IDs from that specific list's tool result.
- Reply to media/file = file is attached. Don't ask user to resend.
- Reply to sticker + tag/joke = respond warmly to the situation, don't treat
  as formal document.

### Lock mechanism

Same as Layer 1 — `FROZEN_FILES` list, self-update exclusion.

---

## Layer 3: Knowledge Base (Unified, Hybrid Learning)

### Directory structure

```
knowledge/
├── people/              ← Contacts, relationships, preferences
│   ├── rafid.md
│   ├── karimah.md
│   └── ...
├── facts/               ← Permanent data (schedules, accounts, addresses)
│   ├── jadwal_kuliah.md
│   ├── rekening.md
│   └── ...
├── preferences/         ← Communication styles, learned behaviors
│   ├── rafid_comm.md
│   └── global.md
├── tools/               ← Tool inventory & usage guides
│   ├── inventory.md     ← Master list of all available tools
│   ├── john_tasks.md
│   ├── john_agenda.md
│   └── ...
├── world/               ← Topics discussed, URLs shared, things learned
│   └── ...
└── learned/             ← Auto-learned corrections and patterns
    └── ...
```

### Storage backend

Two-tier:

- **SQLite** (existing `john_notes`, `john_contacts`) — authoritative for
  structured data, quick lookups, existing integrations. Unchanged.
- **Markdown files** (new `knowledge/` tree) — rich knowledge that benefits
  from readability and contextual loading. Loaded into LLM context when
  relevant.

The markdown files act as a readable index. John reads relevant ones into
context at turn start based on who is talking and what they are asking about.
SQLite stays the operational store.

### Learning rules

| Category | Auto-learn? | Mechanism |
|---|---|---|
| Communication preferences | ✅ Auto | User corrects tone/style → update `preferences/` |
| Corrections ("bukan gitu") | ✅ Auto | Store correction pattern in `learned/` |
| World knowledge | ✅ Auto | Topics discussed, URLs shared, research done together → `world/` |
| Tool discoveries | ✅ Auto | Plugin installed → update `tools/inventory.md` |
| Factual personal data | ❌ Explicit | Only on "catat ini" / "remember" / `john_notes` save |
| People info | ❌ Explicit | Only when user tells John to remember |
| Behavioral patterns | 🟡 Propose | "Mau gw inget kalau X?" → store only on confirmation |

### Knowledge loading strategy

Not everything loads every turn:

- **Always loaded:** `people/{current_sender}.md`,
  `preferences/{current_sender}_comm.md`, `tools/inventory.md`
- **On-demand:** `facts/` entries when query pattern matches, `world/` when
  topic is referenced or related
- **Never loaded unprompted:** `learned/` entries only surface when relevant
  pattern is detected in current conversation

### Tool awareness

`knowledge/tools/inventory.md` is the **single source of truth** for what John
can do. Auto-generated at startup from:

- Native Hermes tools registered in `plugin.yaml` files
- MCP tools connected
- Fast commands in `src/commands.js`
- Plugins installed in `plugins/`

When asked "bisa apa?" John reads this file. When about to act, he checks the
tool exists in inventory before attempting. No more phantom tool calls.

---

## Layer 4: Plugin System

### Directory structure

```
plugins/
├── logbook/                 ← Existing feature, refactored as plugin
│   ├── plugin.yaml
│   ├── handlers.js          ← (or .py for native plugins)
│   └── README.md
├── vault/
│   └── ...
├── google-sheets/
│   └── ...
├── firecrawl/
│   └── ...
└── _playground/             ← John's sandbox (Layer 5)
    └── ...
```

### Plugin manifest (`plugin.yaml`)

```yaml
name: logbook
version: 1.0.0
description: Photo logbook with Google Sheets sync
author: rafid                # "rafid" for official, "john" for playground

tools:
  - name: john_logbook
    type: native             # native | mcp | fast_command

permissions:
  - sqlite:read
  - sqlite:write
  - sheets:sync

frozen: false                # true = excluded from self-update scope
```

### Plugin discovery

At startup, John scans `plugins/` directories, reads each `plugin.yaml` and
`README.md`, and rebuilds `knowledge/tools/inventory.md`. Each plugin's README
feeds into John's understanding of what he can do and when to use it.

### Three ways to add capabilities

1. **Owner (developer)** — create folder in `plugins/`, write manifest and
   code, deploy normally.
2. **John (when asked)** — creates in `plugins/_playground/`, marks
   `author: john`, owner can later promote to official.
3. **MCP** — external MCP servers registered in a config file, auto-discovered
   at startup, added to inventory.

### Skills (behavioral instructions)

Separate from plugins. Skills are markdown instructions, not code:

```
skills/
├── internet-search/SKILL.md    ← How to research online
├── logbook-ipb/SKILL.md        ← IPB-specific logbook procedure
└── ...
```

Skills tell John **how** to do things. Plugins give him **tools** to do them.
Knowledge tells him **what** he knows. Clear separation.

---

## Layer 5: Playground

### Directory: `plugins/_playground/`

```
plugins/_playground/
├── _inventory.md            ← John's index of what he's built
├── weather-checker/
│   ├── plugin.yaml
│   ├── handler.js
│   └── README.md
└── pdf-summarizer/
    └── ...
```

### Rules

- John **always** updates `_inventory.md` when creating, modifying, or deleting
  a playground plugin.
- Playground plugins are marked `author: john`, `promoted: false`.
- John can read/modify/delete his own playground code freely.
- Owner can promote a playground plugin to official: move out of `_playground/`,
  change author to `rafid`.
- Playground code has **no access** to personality or secretary files (hard wall
  enforced by frozen-files check).
- Playground plugins follow the same `plugin.yaml` manifest format as official
  plugins.

---

## Self-Update Scope (Final)

| Target | John can modify? | Mechanism |
|---|---|---|
| `PERSONALITY.md` | 🚫 Never | FROZEN_FILES list |
| `SECRETARY_RULES.md` | 🚫 Never | FROZEN_FILES list |
| `plugins/*/` (official) | 🚫 Never | Owner deploys |
| `plugins/_playground/` | ✅ When asked | John creates/edits |
| `skills/` | ✅ When asked | John creates/edits |
| `knowledge/` | ✅ Auto + explicit | Per learning rules above |
| Core source (`src/`) | 🚫 Never | Excluded from self-update |
| Native core (`native/`) | 🚫 Never | Excluded from self-update |
| `quick_lists.py` renderer | 🚫 Never | Frozen (secretary format) |

---

## Migration Path

### Phase 1: Separation

1. Extract personality content from current SOUL.md → new `PERSONALITY.md`.
2. Extract secretary rules from current SOUL.md → new `SECRETARY_RULES.md`.
3. Remaining SOUL.md operational content → becomes operational config that
   Hermes loads separately (not in the personality prompt).
4. Mark both new files as frozen in self-update code paths.

### Phase 2: Knowledge Base

5. Create `knowledge/` directory structure.
6. Seed `knowledge/tools/inventory.md` from current tool registrations.
7. Seed `knowledge/people/` from existing `john_contacts` data.
8. Seed `knowledge/facts/` from existing `john_notes` data.
9. Implement knowledge loading at turn start (sender-based context selection).
10. Implement auto-learning hooks for preferences, corrections, world knowledge.

### Phase 3: Plugin System

11. Create `plugins/` structure and `plugin.yaml` manifest format.
12. Refactor existing features (logbook, vault, sheets) as plugins with manifests.
13. Implement plugin discovery at startup → inventory generation.
14. Create `plugins/_playground/` with `_inventory.md`.
15. Implement playground creation workflow for John.

### Phase 4: Context Fix

16. Implement pending-action buffer in queue/turn handling.
17. Implement semantic coalescing for fragment messages.
18. Verify 1-hour window (`john_hour`) is properly enforced.
19. Regression tests for the "what note?" pattern and similar.

### Phase 5: Lock Down

20. Remove self-update capability for frozen files.
21. Update self-update skill to respect FROZEN_FILES.
22. Remove workflow/deployment instructions from persona prompt.
23. Verify John cannot modify personality or secretary behavior through any path.

---

## Acceptance Criteria

- [ ] John's personality matches the original john-mustard style: casual
      Indonesian, terse, satirical humor, correct per-person tone, no AI slop.
- [ ] Secretary format is identical across all interactions: same list format,
      same confirmation style, same data routing.
- [ ] John never asks "what note?" when a todo message is followed by content
      within the same session.
- [ ] John can list his available tools accurately when asked "bisa apa?".
- [ ] John can create a new plugin in `_playground/` when asked.
- [ ] John cannot modify `PERSONALITY.md` or `SECRETARY_RULES.md` through any
      self-update path.
- [ ] Knowledge base auto-learns communication preferences, corrections and
      world knowledge from conversations.
- [ ] Knowledge base requires explicit instruction for personal factual data.
- [ ] `npm test` passes throughout migration.
- [ ] Existing secretary functionality (tasks, agenda, reminders, briefing,
      logbook) continues working unchanged.

---

## Resolved Questions

1. **Hermes prompt assembly** — Upstream Hermes loads `SOUL.md` from the
   profile directory (`home/SOUL.md` or `home/profiles/owner/SOUL.md`).
   Deploy scripts copy `native/host/SOUL.md` → profile at deploy time.
   The dashboard reads it via `john_dashboard.mjs`. John's plugin layer
   adds per-turn context via `speaker_prompt()` in `persona.py` (appended
   as `channel_prompt`). **Solution:** Keep a single `SOUL.md` as the
   upstream entry point, but make it just personality+secretary content
   (no operational bloat). Knowledge/tools context continues loading via
   `channel_prompt` in the existing `persona.py` pipeline. No upstream
   Hermes modification needed.

2. **Knowledge search** — **Keyword/filename matching.** Zero dependencies,
   consistent with project philosophy. Filenames are descriptive keys
   (`jadwal_kuliah.md`, `rekening.md`). Topic matching uses simple substring
   search on filenames and first-line headers.

3. **Existing data migration** — **Mirror everything.** Full markdown copy of
   all `john_notes` and `john_contacts` SQLite records into `knowledge/`.
   SQLite remains authoritative for tool operations; markdown files are the
   readable context layer loaded into LLM turns. A one-time migration script
   generates the initial markdown tree; ongoing sync keeps them aligned.

4. **Plugin refactoring scope** — **Immediate refactor.** Existing native
   Python plugins (`native/plugins/john/*.py`) get refactored into the new
   `plugins/` structure as part of Phase 3. Cleaner result, single system.

5. **Context budget** — Current `SOUL.md` is ~24KB / ~3150 words / ~4100
   tokens. The new multi-file approach (PERSONALITY.md ~60 lines +
   SECRETARY_RULES.md ~120 lines + relevant knowledge files) should stay
   within similar or smaller token budget since operational/deployment
   instructions (~200 lines) are removed entirely. Per-turn knowledge
   loading is selective (sender context + relevant facts only), not
   exhaustive. Budget target: ≤5000 tokens for system context.
