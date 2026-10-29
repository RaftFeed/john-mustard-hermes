#!/bin/sh
set -eu
mkdir -p /run/sshd /workspace/home /skills
chown 1000:1000 /workspace /workspace/home /skills
# The account has no usable password; only the dedicated public key can log in.
exec /usr/sbin/sshd -D -e
