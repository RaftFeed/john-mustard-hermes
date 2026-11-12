# Flash account fallback

## High selection — 2026-11-13 WIB

The policy also covers exact Antigravity Flash High, with the same deadlines,
account cooldown, cancellation and two-slow-attempt bound as Low. Versioned parent
default is now High; workers/delegation are unchanged. High timeout regression,
nine router tests and 284 native tests passed. Release `be9960f` is activated;
both live defaults are High and the recreated router's read-only helper hash
matches the release. Native no-tools probe confirmed effective High in 22.53s;
bridge connected, queue 0, all other config/account identities unchanged. See
PROJECT_CONTEXT.md for details; the Low readback below is historical.

## Verified activation — 2026-11-13 WIB

Release `0b8492d` is pushed on main and active through the official native
deployer (284 native tests passed, active/healthy ledgers match). Both profile
defaults are Low; semantic readback confirms all other configuration unchanged,
20 aliases each and sole default WhatsApp transport. Bridge connected, queue 0,
service active, NRestarts=0.

Coolify's source definition pins the inspected image digest and four read-only
overlay mounts. Container recreation retained original data/environment/command/
ports/networks; mounted hashes match the reviewed release. Account identities,
router settings and all 14 active AG accounts match the pre-activation snapshot.
No credentials, history or business data were reset.

The isolated actual HTTP handler passed all four synthetic scenarios below,
including partial error ordering before DONE. Direct requested-Low response took
3.17s; isolated native agent confirmed effective Flash Low in 3.18s. These short
probes do not establish end-to-end WhatsApp latency or receipt. No outgoing
WhatsApp probe was sent; incoming acceptance remains untested.

## Contract and inspected runtime

Versioned parent default is `ag/gemini-3.8-flash-low`. Worker/delegation choices,
aliases, transports and provider configuration are unchanged. Exact Low on managed
router endpoints bypasses native model cooldown, including stale persisted bans;
other models retain the existing native policy. `localhost:20128` and
`127.0.0.1:20128` share the existing cooldown key for other models.

Read-only inspection found installed decolua/9router 0.5.116. Chat route loads
compiled chunks 9489 (module 79489 account loop), 8895 (module 92500 core/executor),
238 (module 80238 credential selector), and 9100 (connection persistence). The
route's trace and webpack chunk list confirm those runtime paths. Editing
`open-sse/handlers/chatCore.js` alone would not affect this build.

No inspected setting supplies meaningful-first-response account rotation.
Existing stream watchdog resets on bytes, including heartbeats. Account success
cleanup clears `modelLock_*`, including `modelLock___all`; therefore the proposal
uses separate account field `johnSlowAccountUntil`. It persists through existing
transactional `updateProviderConnection`, never direct SQLite writes. Selection
adds an exclusion alongside existing auth/model/quota gates. Expired fields need
no cleanup. Concurrent success cannot clear this field. Other providers ignore it.

For exact Antigravity Flash Low or High, wait at most 45 seconds per attempt for content,
reasoning, tool call or terminal response. Headers, comments, usage and role-only
events do not qualify. Abort timeout attempt, persist exactly three hours on that
account, then immediately select another eligible account with the same model.
At most TWO slow attempts per request (90 seconds first-response waiting plus
normal translation/store overhead); return 503 after second. Third account is
untouched. No 24-hour escalation. Cancellation returns 499 without penalty or
rotation. No retry after content/tool commitment; partial upstream failure emits
explicit terminal SSE error. Precommit buffer is bounded to 1 MiB. HTTP/auth/quota
failures retain existing handling, distinct from slow-account counting.

## Reproduce offline

Copy only package version and the three guarded chunks from the target image into
`COPIED_APP/package.json` and `COPIED_APP/.next/server/chunks/`. Do not copy data or
credentials. Run with Node22:

```sh
node native/router/prepare-overlay.cjs COPIED_APP OVERLAY_OUTPUT
ROUTER_RUNTIME_FIXTURE=COPIED_CHUNKS node --test tests/router-account-latency.test.js
```

`COPIED_CHUNKS` also needs unmodified 9100.js for transactional-store regression.
Generator rejects version/hash/anchor drift before output. No downloaded bundles
are committed. Fixture test executes actual patched compiled outer loop and
credential selector, exact executor expression, and store success normalization
with synthetic accounts/executors; it does not claim full HTTP/live acceptance.

## Operational activation and rollback procedure

1. Confirm reviewed SHA on main. Take private configuration/code backups and
   record rollback release/image plus original Coolify service definition. Never
   print secrets, account addresses or rows. Verify **zero active native turns and
   workers**, zero active router requests, and exactly one WhatsApp consumer before
   any restart; defer if busy. Preserve all 14 existing AG accounts and other
   providers. Compare counts and redacted hashes, not private records.
2. Prepare overlay against fresh copies of exact running chunks; rerun runtime
   fixture test. Through existing authenticated Coolify management, retain complete
   current custom service configuration and add persistent read-only bind mounts:
   `OVERLAY_OUTPUT/account-latency.cjs:/app/john-overlay/account-latency.cjs:ro`
   and each `OVERLAY_OUTPUT/chunks/{238,8895,9489}.js` to corresponding
   `/app/.next/server/chunks/NAME.js:ro`. Pin inspected image digest. Preserve all
   settings/environment/networks/credentials/ports and existing
   `/home/ubuntu/john-mustard/9router-data:/app/data`. Do not recreate service from
   a generic template. Redeploy through Coolify; verify mounted hashes/version.
3. Deploy exact main SHA with official `native/scripts/deploy_host.py --repo REPO
   --sha FULL_SHA --root NATIVE_ROOT`, using existing dependency interpreter from
   external operator/systemd unit (never gateway cgroup). This installs native Low
   exemption before changing live default. Verify healthy release/connected bridge.
4. With idle barrier still satisfied, use same interpreter:
   `python RELEASE/native/scripts/set_flash_low.py --root NATIVE_ROOT`.
   This invokes native `set_config_value` for **model.default only**, once for each
   existing default/owner profile; no YAML hand edit or broad provisioning. Restart
   through existing native service only after safe-turn check. Read back Low in
   both profiles, unchanged delegation/workers, alias mappings/counts and transport
   default=true/owner=false. Verify one WA consumer and unchanged data/history.
5. Perform no-messaging isolated authenticated router acceptance before owner
   incoming acceptance: injected slow first/healthy second, two slow/third untouched,
   cancellation and partial failure. Observe persisted cooldown using account API
   or store with redacted output. Do not send WhatsApp probes. Record full HTTP
   acceptance separately; fixture tests alone do not prove it.

Rollback: restore previous Coolify definition/mounts and pinned image, previous
native release via official deployment, and prior `model.default` through native
setter in both profiles. Retain all persisted data/history and custom account
cooldown fields; never restore old live databases over newer data. If any version
or hash differs, stop and regenerate/review patch rather than bypass guard.

The procedure above was completed for the reviewed release. Synthetic HTTP
acceptance used an isolated network, store and shortened test-only timeout;
production retains 45 seconds and three hours. Original private backups and
operational receipts are retained outside Git.
