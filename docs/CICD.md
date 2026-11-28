# Hermes CI/CD

The production branch is `main` in `RaftFeed/john-mustard-hermes`. Pushes run the full Node/Python test suite. Deployment starts only after tests pass; PRs cannot deploy.

GitHub Actions delivers a Git bundle through a dedicated SSH key restricted to `scripts/ci-receive.sh`, installed as `/home/ubuntu/.local/libexec/john-hermes-ci-receive.sh`. Repository secrets: `HERMES_DEPLOY_HOST`, `HERMES_DEPLOY_USER`, `HERMES_DEPLOY_KEY`, `HERMES_DEPLOY_KNOWN_HOSTS`. The host key is pinned. No GitHub token is stored on the VPS.

The receiver verifies the requested SHA and bundle, acquires the deployment lock, refuses tracked drift/non-fast-forward history, and advances `main`. The existing `compose.vps-runtime.yml` stays server-local. `.env`, database, vault, generated skills/workspace, WhatsApp session and shared services are preserved.

## Services and validation

- Every deployment rebuilds the bot.
- Changes under `hermes_bridge/`, the native smoke script or `.dockerignore` also rebuild `hermes-chat`.
- Changes under `agent_workspace/` rebuild the coding sandbox when `data/agentic.enabled` exists. `setup-agent-workspace.sh` writes that marker after provisioning; CI requires the dedicated keys and does not generate them or run sudo.
- Compose files, deployment scripts or the workflow rebuild all managed services. Rerunning the currently deployed SHA does the same, providing a full rebuild/verification entry point.
- The agentic overlay is included only for provisioned opt-in installations. Provider gateway, shared Python runner, scheduler and WhatsApp transport are not recreated by this pipeline.

All selected images are built before any container switches. Health checks cover the bot, bridge and opted-in sandbox SSH/runtime. Bridge/sandbox rebuilds also run bridge unittests and a native coding smoke test (write file, Node test, Git commit, create/read skill across workers). The smoke test uses a local fixture provider and sends no WhatsApp messages.

## Rollback

A failed build restores the prior checkout while leaving containers running. A failed startup, health check or native verification restores the prior checkout and the exact captured container image IDs, without fetching or rebuilding dependencies. Runtime data and user-created workspace/skills are never rolled back. After rollback the checkout is detached; a later successful main deployment restores the main branch. Status, SHA and selected services are recorded in `data/ci-deploy.status`. No WhatsApp notifications are sent by this pipeline.

The receiver runs the deploy script from the last trusted checkout. When installing this expanded pipeline for the first time, the first push can still use the prior bot-only script; rerun the workflow after that commit reaches the VPS to exercise the new full-stack path.

Before the initial main migration, existing tracked drift and the listed feature files are preserved in a VPS stash and an independent archive. Existing imported skills and private runtime state are not stashed or committed.
