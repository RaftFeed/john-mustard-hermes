# John secretary flow on native Hermes

Activation checkpoint, 2026-11-12 WIB: release 8f80648 is active with 282 pinned
native tests passing. Owner daily briefing is configured as one no-agent native
cron at 07:00 Asia/Jakarta, first next run 2026-11-13T07:00:00+07:00. Its script
sends todo then events as two native messages; cron delivery is local to avoid a
third bubble. Time is changeable through john_briefing configure. Existing future
owner todo/event reminders were reconciled successfully; old generations remain
paused and past one-shots are not replayed. Actual scheduled WhatsApp receipt
remains pending. See PROJECT_CONTEXT.md for verification boundaries.

Reference: `RaftFeed/john-mustard` main at
`16d78e8ef4b06156de722adefb7540dd7dd04957`, inspected 2026-11-04.
The native gateway remains the only conversation runtime and scheduler.

## User contract

John accepts ordinary Indonesian WhatsApp requests. The user need not pick
tools, name skills, or request delegation. Daily secretary work uses business
tools; coding requests use owner host tools and may delegate complex work to
OpenCode. The SOUL policy preserves concise answers and current-sender identity.
Group intake still requires an actual tag or reply to John. Owner host privileges
remain restricted to authenticated owner DM.

| Request | Native behavior |
| --- | --- |
| Catat tugas proposal deadline Jumat | Persistent task, optional deadline, native H-1/due alerts |
| Tugas Jumat apa? | Exact Asia/Jakarta date filter, active tasks unless otherwise requested |
| Hapus deadline proposal | Update deadline to null and pause old task alerts |
| Besok rapat jam 9 | One SQLite event, native H-1 and start alerts |
| Reply event: ingetin lagi jam 10 | Separate reminder, no mutation of the original event |
| Reply event: undur ke jam 10 | Update the event, preserve custom alert lead time, replace old cron jobs |
| Reply event: jam 10 aja | Ask whether to move the event or add a reminder |
| Jadwal kuliah mingguan | Read the saved schedule note, not a fabricated calendar entry |
| Nomor 2 selesai | Resolve against the referenced list and use its actual record ID |
| Pulihkan tugas/agenda terhapus | List deleted rows in scope, restore the identified row and reconcile alerts |
| Simpan lampiran ini | Copy an actual allowed-cache file into Vault; return verified record |
| Cari proposal di brankas | Match filename/summary text in the latest 200 records |
| Perbaiki fiturmu | Owner coding flow, verify changes, commit/push each logical change |

New personal reminders/events go through `john_agenda`, which writes the existing
SQLite schema and reconciles native cron. Generic scheduled agent work still uses
native cron directly. Existing migrated reminder jobs are replaced only when that
record is explicitly changed/reconciled; other existing schedules are untouched.
Historical scheduled-action rows must be managed as native agent jobs.

One-shot jobs do not replay missed alerts. Recurring jobs preserve WIB wall time;
monthly/yearly early alerts crossing a month boundary use a small no-agent daily
calendar check. Date-filtered lists include matching recurring occurrences through
`occurrence_at`. Explicit completion/deletion pauses owned jobs. Restoring creates
fresh generations rather than reviving exhausted one-shot jobs. Current-row checks
suppress obsolete alert scripts after a schedule changes.

## Verified results and boundaries

The regression suite exercises real legacy-schema SQLite data, scope isolation,
WIB date boundaries, task restore, event rescheduling, separate follow-up reminders,
recurrence, Vault containment and partial cron failures. A native-cron integration
test creates, lists, pauses and restores fixture-only jobs in an isolated profile;
it never delivers WhatsApp messages or modifies production business data.

A synthetic tool-selection probe through the configured 9Router Sonnet model
selected event creation, separate follow-up reminder creation, and schedule-note
lookup correctly; an ambiguous bare-time reply requested clarification. This is
a policy probe, not an end-to-end WhatsApp test. It exposed an epoch calculation
error before release: time schemas now prefer offset-qualified ISO values, parsed
and validated by Python, while preserving integer compatibility.

The reply rules and automatic coding delegation choice are model policy. They do
not create a deterministic visual-number resolver or guarantee every model choice.
When the referenced list is unavailable, John must clarify instead of mapping the
number to an arbitrary database ID. Real WhatsApp acceptance remains necessary.

Storage success is distinct from alert scheduling and confirmed delivery. Tool
results expose `native_reminders`; a scheduling failure leaves the data intact and
must be reported as partial success. Emitting a cron message is not a delivery
receipt. The production adapter, provider and delivery retries remain native.

This change does not restore retired `#` commands, cross-contact messaging,
document-sharing ACLs, semantic Vault search or promise full legacy PDF/conversion
parity. Existing native media/owner file tools remain available within their scope.
Group members can use scoped task/note tools, but creating/cancelling scheduled
agenda delivery remains owner-DM only because only that profile has native cron.

## WhatsApp acceptance examples

Use a clearly named disposable fixture and a future time:

1. “John, catat acara UJI SEKRETARIS besok jam 09.00 WIB.” Expect one event,
   H-1 and start alerts, concise confirmation.
2. Reply to that result: “Ingetin lagi jam 10.00 di hari yang sama.” Expect a
   separate reminder; the event stays at 09.00.
3. “Acara besok apa?” Expect the event only; “pengingat besok apa?” distinguishes
   the follow-up reminder.
4. Reply to the event: “Undur ke jam 11.00.” Expect its old alerts paused and new
   ones at 10.00/11.00; the separate follow-up reminder is unchanged.
5. Delete the named fixture event and separate reminder. Expect their alerts
   paused. Restore only when explicitly requested.

Deployments install the committed SOUL into both profiles before restart and
restore the previous SOUL alongside code if health verification fails.


## Multi-user scope

Every admitted WhatsApp DM owns its tasks, agenda and reminders. Each group has
a shared scope for all members, separate from DMs and other groups. Owner
messages inside groups retain group scope. Model arguments cannot choose a chat,
database, script or recipient. Existing transport admission allowlists remain.

Agenda mutations and task deadlines reconcile no-agent native cron through an
internal business capability. Restricted models do not receive generic cron or
host tools. Delivery is pinned to the originating chat. The existing gateway
ticker serves default/owner profiles; no parallel scheduler is introduced.
Completing, deleting or rescheduling pauses old jobs, and generated scripts
recheck scoped data before emitting. Saving and active scheduling remain
separate outcomes. Old inactive reminders are not automatically replayed.


## Daily briefing (pending root deployment)

`john_briefing configure` (owner DM only) sets HH:MM WIB delivery time (default 07:00).
Delivery target is always the authenticated owner chat_id — no model-supplied recipient.
Two daily WhatsApp bubbles: active todos then future events only (no plain reminders,
no scheduled_action rows). Links in stored event messages are preserved as-is.

Delivery contract: exclusive_lock prevents concurrent runs. Claim-before-send: sets
`todo_claiming`/`event_claiming` before each attempt; if set without `sent` on next run,
aborts without replay. `skipped` from transport is NOT treated as sent. Second bubble
only sent after first confirmed. Partial delivery (first sent, second failed) is preserved;
only second bubble retried on next run. Saved target verified against both original
captured aliases (at configure time) AND current `JOHN_OWNER_IDS` at execution.

`reconcile_reminders`: walks all active owner todos and future events; derives exact
current versioned job names (from `john_native_agenda:{id}` generation + revision +
stage); resumes only paused future-firing jobs with exact current names; never resumes
exhausted, old-revision or past-stage jobs. After pre-resume, runs AgendaCron.sync and
verifies every eligible future stage is actually enabled. Aggregate ok is monotone AND.

Cron job uses `no_agent=True` and `deliver=local`; generated script self-delivers two
bubbles. No test sends during configure; root handles 07:00 activation and live delivery.
