# Hermes CI/CD

The production branch is `main` in `RaftFeed/john-mustard-hermes`. Pushes run the full Node/Python test suite. Deployment starts only after tests pass; PRs cannot deploy.

GitHub Actions delivers a Git bundle through a dedicated SSH key restricted to `scripts/ci-receive.sh`, installed as `/home/ubuntu/.local/libexec/john-hermes-ci-receive.sh`. Repository secrets: `HERMES_DEPLOY_HOST`, `HERMES_DEPLOY_USER`, `HERMES_DEPLOY_KEY`, `HERMES_DEPLOY_KNOWN_HOSTS`. The host key is pinned. No GitHub token is stored on the VPS.

The receiver verifies the requested SHA and bundle, acquires the deployment lock, refuses tracked drift/non-fast-forward history, advances `main`, and recreates only the Hermes bot using the production Compose overlays. The existing `compose.vps-runtime.yml` stays server-local. `.env`, database, vault, skills not tracked by Git, WhatsApp session and shared services are preserved. Changes to bridge/shared infrastructure require their own reviewed deployment.

A failed startup switches to the prior commit, rebuilds the prior bot and reports failure to Actions. This rolls back code, not database or user activity. After rollback the checkout is detached; a later successful main deployment restores the main branch. Status is recorded in `data/ci-deploy.status`. No WhatsApp notifications are sent by this pipeline.

Before the initial main migration, existing tracked drift and the listed feature files are preserved in a VPS stash and an independent archive. Existing imported skills and private runtime state are not stashed or committed.
