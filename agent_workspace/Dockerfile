FROM node:24-slim AS node
FROM python:3.14-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
RUN apt-get update && apt-get install -y --no-install-recommends \
    openssh-server git ripgrep chromium curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -u 1000 -o -d /workspace/home -s /bin/bash agent \
    && usermod -p '*' agent \
    && mkdir -p /etc/ssh/private && chmod 700 /etc/ssh/private
WORKDIR /opt/hermes
RUN git init && git remote add origin https://github.com/NousResearch/hermes-agent.git \
    && git fetch --depth 1 origin 4e724ccad491be155fb7cbb8e64eaaee059bf80d \
    && git checkout --detach FETCH_HEAD && pip install --no-cache-dir -e '.[mcp]' \
    && npm install -g typescript@5.9.3 typescript-language-server@6.0.2 pyright@1.1.414
ENV PYTHONPATH=/opt/hermes PYTHONUTF8=1
COPY hermes_bridge/ /bridge/
RUN chmod -R a+rX /bridge
COPY --chmod=755 agent_workspace/entrypoint.sh /usr/local/bin/workspace-entrypoint
COPY --chmod=644 agent_workspace/sshd_config /etc/ssh/sshd_config
WORKDIR /workspace
EXPOSE 2222
ENTRYPOINT ["workspace-entrypoint"]
