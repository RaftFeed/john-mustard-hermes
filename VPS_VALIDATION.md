# VPS validation — 21 October 2026

Checkout: /home/ubuntu/john-mustard-hermes, branch codex/hermes-migration.
The original /home/ubuntu/john-mustard checkout and running services were not
changed or stopped. The migration checkout was cloned from a Git bundle and its
origin points to the private john-mustard-hermes repository.

## Completed

Three Linux ARM64 images built successfully from runtime commit 0d6dbf1:

- john-mustard-hermes-bot:0d6dbf1
- john-mustard-hermes-whatsapp:0d6dbf1
- john-mustard-hermes-chat:0d6dbf1

Builds used a dedicated BuildKit builder capped at 1200 MB memory and 0.5 CPU.
The builder was stopped after completion. Two idle SSH build connections reset,
but image inspection and complete build logs confirmed successful exports.

All 175 Node tests passed inside the ARM64 bot image. The first test invocation
used a read-only workspace and no network; file-fixture and DNS checks correctly
failed. A writable disposable copy with DNS enabled passed without test changes.
No production configuration or database was mounted into those test containers.

Official pinned native bridge helper/allowlist/reconnect tests passed in the ARM64
WhatsApp image. An additional offline image smoke started the actual bridge and
verified patched identity, authenticated proxy, and media-path rejection. That
container had neither external networking nor an account session.

The actual Hermes worker image also passed a cross-container smoke: two provider
callbacks with a model double and exactly one verified task mutation. Its network
namespace had no external network. All four Python bridge unit tests passed in
that image. Temporary test containers were removed afterward.

A private migration .env was prepared from the existing provider configuration,
with new distinct chat-bridge, WhatsApp-bridge, and dashboard credentials. Secrets
were never printed. Native sessions/cache directories are private. No account is
paired and no migration bot/scheduler is running.

## Remaining before cutover

1. User scans the native Hermes pairing QR from WhatsApp Linked devices.
2. Capture a consistent final database/vault/skills/config backup and migration
   copy before switching writers. No live production state has been copied yet.
3. Use compose.vps-shared.yml when retaining the existing 9router and runner.
   This preserves provider OAuth state in its existing service; do not start a
   second 9router on a copied live OAuth data directory.
4. Stop the old bot, scheduler, and WAHA consumer before starting the new consumer
   on the same number. Keep the original files and paired session for rollback.
5. Run actual provider, DM/group/media/reply/reminder and restart acceptance checks.
   Offline smoke tests do not certify account-level delivery or production parity.

The optional VPS overlay joins the existing john-mustard_bot-net network. Start
only the new bot/chat/WhatsApp services with --no-deps; start the new scheduler
only after the old scheduler is stopped. Review the resolved Compose model first.
The overlay does not start or modify the shared services by itself.
