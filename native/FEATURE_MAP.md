# Native migration feature map

Candidate preparation is in progress. This table describes the intended final
ownership; it is not a claim that production already uses the candidate.

| Existing feature | Native destination | Data/behavior boundary |
| --- | --- | --- |
| Cross-chat WhatsApp text | `john_send_wa`, `outbound_wa.py` | Verified owner DM or group send, one destination, default loopback bridge only. Clear requests send directly with `pesan: false`. Confirm privately when required. |
| WhatsApp reception, FIFO, sessions, responses | Upstream Gateway and unpatched official bridge | One account consumer; preserve auth/session backup |
| Custom ReAct/model callback/outer guards | Native agent, tool registry, provider fallback | Retire custom controller after verified native turns |
| Provider key rotation/cascade | Native credentials and fallbacks, existing provider endpoint where needed | Configure media/STT independently; no embedded secrets |
| `#` commands and keyword routing | Native conversation/tools/commands | Owner approved retiring the prefix layer; no mandatory `/john` |
| Personal todo/deadlines | `john_tasks` plugin | Existing SQLite IDs, status and timestamps; native todo_list remains a session planner |
| Notes/contact directory | `john_notes`, `john_contacts` | Chat scope for notes, owner-only global contacts |
| Vault documents/evidence | `john_vault` | Persistent files, explicit path containment; private owner access |
| Photo logbooks, book selection, CSV/evidence export | `john_logbook`, pre-dispatch evidence hook | Store evidence/draft before analysis; retain missing metadata and revisions |
| Sheets monitoring copy | John Sheets client invoked through native scheduling | Local data authoritative, per-book IDs, dirty/retry state, no duplicate concurrent provisioning |
| Existing reminders/events | Native cron migration plus `john_agenda` historical lookup | Preserve old rows and state; one scheduler only; scope delivery to authorized targets |
| Persistent owner jobs/goals | Native cron and `/goal` | Inventory old active jobs before switching; never silently rerun completed work |
| Coding, process, files, browser, delegation | Native tools in owner sandbox | No root, Docker socket, production mount or group escalation |
| Skills/crystallizer/sync | Native skill management and compatible skill-factory workflow | Preserve personal skills/assets; retire duplicate skill controller |
| Conversation memory/search | Native per-profile memory/state/session search | Keep legacy DB archive; do not cram historical notes into bounded MEMORY.md |
| Image/video/VN | Native vision, video toolset and inbound STT | Verify real provider capability and honest failure behavior |
| Speech output | Native TTS configuration or native provider extension | Check existing voice/provider compatibility before cutover |
| PDF/OCR/heavy compute runner | Native sandbox with required utilities | Keep runner until all callers and required capabilities are replaced |
| Dashboard | Native dashboard | Private binding/auth; John data via plugin tools, no unverified claim of an identical UI |
| Backlogs/feature requests and legacy chat history | Retained legacy SQLite/archive; native goals/tasks for new work | No dropped tables or data; duplicate legacy command APIs retired |
| VPS administration extension | Native owner terminal/SSH configuration | Audit host gateway callers before retiring manageRemoteServer |
| CI/deploy | Native candidate build and controlled cutover | Preserve existing tests; no second consumer on ordinary preparation pushes |

Plugin validation passes all required checks. The validator also flags
`gateway.session_context.get_session_env` as a private import, although the same
pinned upstream's developer plugin guide explicitly recommends it for reading
`HERMES_SESSION_*` identity (line 1751). The implementation follows that documented
task-local API. `ctx.session_surface()` alone does not provide sender/chat IDs;
replacing it with ambient environment reads would weaken identity isolation.
