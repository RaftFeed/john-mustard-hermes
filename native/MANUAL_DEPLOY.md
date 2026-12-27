# GitHub Actions release for John native

Pushes to `main` trigger **Deploy John Native**. The workflow runs CI and
deploys the tested SHA on the VPS if it is still GitHub main. Pull requests run
CI. A superseding push triggers its own run. If the idle check defers a rollout,
retry the run after the active conversation ends.

**Run workflow** on `main` remains available. The default `check` shows the
GitHub main SHA and the healthy WhatsApp release without a restart. Select
`deploy` to test and deploy the current main SHA manually.

## WhatsApp startup checks

Check the default profile before retrying a failed rollout. In the pinned
Hermes version, `group_policy: open` requires an explicit allow-all opt-in.
The John deployer checks for the WhatsApp-specific `WHATSAPP_ALLOW_ALL_USERS`
in that profile's environment file, a DM policy of `allowlist` and an explicit
nonempty list of permitted senders without wildcards. The preflight never
writes an opt-in or changes the group's policy.

The WhatsApp opt-in also affects gateway authorization. Before enabling it,
verify in isolation that the bridge still drops an unknown DM and admits an
allowed DM, that a previously unlisted group reaches the normal mention rules,
and that no group can use owner tools. Keep the owner transport disabled.
Do not enable the gateway-wide flag as a workaround.

With the current receiver installed, Actions lists failed native tests and their final error
lines. The full output is in `tests-<sha>.log` in the native installation. A
commit replaced by a newer push is skipped with a notice, also with an older
installed receiver.

If Actions reports only a systemd unit failure, inspect that unit and
`john-native` in the operator's user journal. Compare the requested SHA with
the release records and code link. A rollback can restore the code while the
same persisted configuration still prevents startup. Confirm the service and
expected WhatsApp bridge session independently before reporting recovery.

## One-time VPS connection

Use the native operator account that owns the `john-native` user service.
Install [receive_deploy.py](scripts/receive_deploy.py) from a reviewed main
revision into the existing native installation's `launchers` directory, owned
by that operator. Point only the GitHub Actions deploy key entry in the
operator's SSH authorized keys at this installed file. Releases do not update
this copy, so reinstall it whenever `receive_deploy.py` changes. Use the actual absolute
path to system Python and to the receiver. Keep the rest of the authorized keys.

```text
restrict,command="/usr/bin/python3 -I /absolute/native/root/launchers/receive_deploy.py" ssh-ed25519 <actions-deploy-public-key>
```

The Actions secrets `HERMES_DEPLOY_HOST`, `HERMES_DEPLOY_USER`,
`HERMES_DEPLOY_KEY` and `HERMES_DEPLOY_KNOWN_HOSTS` must match that endpoint and
its pinned host key. The operator's existing `john-native-github` identity
must be able to read main with host verification enabled. Put the absolute
Python path from the service's Hermes dependency environment in
`launchers/receive-deploy-python`, one path per file. Refresh this selection
when the service switches dependency environments.

Run `check` once to verify the connection, remote main, deployment Python,
release ledgers, code link, service and WhatsApp bridge. The legacy bundle
receiver rejects these native commands. Run `deploy` when ready to activate a release. It runs the official
deployer in an external systemd user unit with its native test gate, idle check,
restart, sustained health check and rollback. Unit output stays in the VPS user
journal. The workflow reports success after the active and last-healthy ledgers,
code link and service/bridge health match the requested release.
