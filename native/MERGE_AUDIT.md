# Native integration audit — 2026-11-08 WIB

## Incident and cause

Two later deployments activated main releases `9b0f841` (20:25 WIB) and
`91d2821` (20:39 WIB). Both lacked desktop_runtime.py while the persistent
systemd dependency-runtime override invoked that file under the moving code
symlink. Restoring the first release's file fixed only that release; the next
activation removed the fix. The deployed plugins also came from main, which
had not integrated the multi-user branch.

## Integration decisions

| Area | Resolution |
| --- | --- |
| Release startup | Stable launchers/desktop_runtime.py outside the moving release; installed during provisioning and deployment |
| Incomplete release | Validate and compile desktop_runtime, host_runtime, session_policy and model_latency before switching any live state |
| Deployment tests | Use the invoking dependency-environment interpreter, not the base root/python without OpenAI dependencies |
| Rollback | Restore code, both SOUL profiles, plugin links, unit and stable launcher |
| Group features | Preserve main's john_tag_members, native @all handling and admin error behavior |
| Finance | Preserve main's per-user finance, whitelist and Sheets subfolders |
| Identity | Require bidirectional transport mapping for every non-owner phone/LID pair; no hardcoded authentication exception |
| Todo and agenda | Preserve the newer explicit decision: private DM scopes and shared group scopes; remove old cross-DM expansion for these entities |
| Scheduling | Preserve internal no-agent business cron with origin-only delivery; restricted models never gain generic cron or host tools |
| Media | Preserve live group vision/image tool configuration and owner desktop tools; do not copy whole upstream files across versions |
| Latency | Preserve branch cooldown policy and pinned runtime contracts |
| CI | Preserve main's retirement of legacy SSH/container deployment; do not revive a second consumer |

## Verification and limitations

npm test passed. Merged native suite passed 155 tests, including tag members,
identity, cross-chat denial, shared-group membership, agenda scheduling and
failed-activation rollback. The identity compatibility test now supplies actual
fixture transport proof and also asserts denial before that proof exists.
Deployment tests cover the stable launcher's rollback and rejection of an
incomplete candidate. WhatsApp health checks establish connection, not real
message receipt. No unsolicited message was sent to any user or group.

Merge the integrated history forward; do not cherry-pick only group features
onto the older runtime branch. A future release must pass the runtime preflight
and tests before the code symlink changes. Existing database, vault, WhatsApp
session, provider routes and admission allowlists remain outside code rollback.


Activation: integrated merge `d08d0c0` was pushed to main and the task branch,
then deployed through the corrected native deployer. Its deployment run passed
155 native tests and WhatsApp health connected with no subsequent auto-restarts
observed. The remaining VPS-local direct-image SOUL instruction is preserved in
source. This final prompt/document checkpoint does not change the deployed
business code. Real outbound reply/reminder receipt still needs a user message.


## Follow-up forensic audit and prevention

Chat/tool records identify the exact bypass, not just a release mismatch:

| WIB | Verified action | Consequence |
| --- | --- | --- |
| 20:25:30 | An ad-hoc terminal Python script archived workspace HEAD, switched code and overwrote plugin/SOUL links and active-release.json | No official preflight, test gate or rollback transaction |
| 20:25:43 | A transient user unit scheduled only a gateway restart | Restart loaded a main release lacking the desktop launcher |
| 20:39:00 | The same ad-hoc release-copy procedure ran for the next commit | The release-local repair disappeared again |
| 20:39:17 | Another transient unit scheduled only a restart | Same missing-file failure recurred |

The restart itself was detached correctly; the missing step was a deploy
controller that verifies health and rolls back. This evidence supersedes any
hypothesis that the two incidents used the official deployer. The first repair
was insufficient because it patched only one release. Earlier missing media
constants were a separate live upstream edit; official activation now probes
those imports before changing the running release.

Production now has two gates: official deploy preflight and an independent
stable systemd ExecStartPre release guard. If a manual switch points at an
incomplete release, the guard validates the separately recorded last healthy
release, backs up rejected profile policies, restores code/plugin links and
SOUL, then allows startup. It leaves business data and WhatsApp sessions alone.
The fallback marker is written only after three consecutive healthy checks;
ad-hoc active-release.json writes do not overwrite it. Missing or invalid
fallbacks fail closed rather than guessing a release.

The official deployer refuses to run inside john-native.service's cgroup so its
health/rollback process survives restart. Run it from operator SSH or a separate
systemd user service. John SOUL explicitly forbids ad-hoc symlink/plugin/metadata
replacement and test bypass. All production changes must be integrated to main.

Regression fixtures simulate the original incomplete manual switch, verify
recovery of code and both profile policies, reject escaping/broken fallbacks,
require sustained health, deny in-gateway deployment and retain the old release
when upstream import smoke fails. This catches the observed failure modes; it
does not promise immunity to arbitrary host-level deletion or unrelated outages.


Activation verified: `1542f0b` was committed/pushed directly on main and deployed
through the official controller. Its commit-archive deployment passed all 162
native tests, then three consecutive connected health checks. systemd journal
confirmed the stable ExecStartPre guard validated that release, and the separate
last-healthy marker records the same SHA. Subsequent checks remained active with
NRestarts=0. The expanded recovery fixtures ran against isolated roots; no
intentional production outage or unsolicited WhatsApp message was introduced.
