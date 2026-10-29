FROM python:3.14-slim

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates openssh-client \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/hermes
# Pin the source whose AIAgent and MCP interfaces this bridge targets.
RUN git init && git remote add origin https://github.com/NousResearch/hermes-agent.git \
    && git fetch --depth 1 origin 4e724ccad491be155fb7cbb8e64eaaee059bf80d \
    && git checkout --detach FETCH_HEAD \
    && pip install --no-cache-dir -e '.[mcp]'
ENV PYTHONPATH=/opt/hermes
ENV PYTHONUTF8=1
COPY hermes_bridge/ /bridge/
RUN chmod -R a+rX /bridge && useradd --create-home bridge \
    && mkdir -p /home/bridge/.ssh && chown bridge:bridge /home/bridge/.ssh && chmod 700 /home/bridge/.ssh
USER bridge
WORKDIR /bridge
EXPOSE 8780
CMD ["python", "server.py"]
