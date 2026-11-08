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
