# Manual GitHub Actions release for John native

Use **Deploy John Native → Run workflow** on `main`. The default `check` prints
the GitHub main SHA and the active healthy WhatsApp release SHA without a restart.
Select `deploy` to run the regular CI tests on the selected commit and then
activate that same SHA on the VPS. A newer main commit requires a new run.

## One-time VPS connection

Use the native operator account that owns the `john-native` user service.
Install [receive_deploy.py](scripts/receive_deploy.py) from a reviewed main
revision into the existing native installation's `launchers` directory, owned
by that operator. Point only the GitHub Actions deploy key entry in the
operator's SSH authorized keys at this installed file. Use the actual absolute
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
