FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    openssh-server git ripgrep python3 python3-venv python3-pip curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -u 1000 -o -d /workspace/home -s /bin/bash agent \
    && usermod -p '*' agent \
    && mkdir -p /etc/ssh/private && chmod 700 /etc/ssh/private
COPY --chmod=755 entrypoint.sh /usr/local/bin/workspace-entrypoint
COPY --chmod=644 sshd_config /etc/ssh/sshd_config
EXPOSE 2222
ENTRYPOINT ["workspace-entrypoint"]
