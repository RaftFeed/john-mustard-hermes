#!/bin/sh
set -eu
mkdir -p /run/sshd /workspace/home /skills /state
chown 1000:1000 /workspace /workspace/home /skills /state
chmod 700 /state
# Private, disposable browser profile. No host browser or published CDP port.
# Compose stops the previous sandbox before recreating it. Chromium's persisted
# singleton links otherwise retain the old container hostname and prevent boot.
rm -f -- /workspace/home/.chromium/SingletonLock /workspace/home/.chromium/SingletonSocket /workspace/home/.chromium/SingletonCookie
runuser -u agent -- chromium --headless --no-sandbox --disable-dev-shm-usage --disable-gpu \
  --renderer-process-limit=2 --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 \
  --user-data-dir=/workspace/home/.chromium >/tmp/chromium.log 2>&1 &
(while true; do runuser -u agent -- python /bridge/maintenance.py >/tmp/curator.log 2>&1 || true; sleep 3600; done) &
# The account has no usable password; only the dedicated public key can log in.
exec /usr/sbin/sshd -D -e
