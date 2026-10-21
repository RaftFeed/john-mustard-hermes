FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/hermes
RUN git init && git remote add origin https://github.com/NousResearch/hermes-agent.git \
    && git fetch --depth 1 origin 4e724ccad491be155fb7cbb8e64eaaee059bf80d \
    && git checkout --detach FETCH_HEAD
WORKDIR /opt/hermes/scripts/whatsapp-bridge
RUN npm ci --omit=dev
COPY whatsapp_bridge/ /john-bridge/
RUN node /john-bridge/patch-upstream.js \
    && mkdir -p /session /app/whatsapp/inbound/image /app/whatsapp/inbound/document /app/whatsapp/inbound/audio /app/whatsapp/outbox \
    && chown -R node:node /session /app/whatsapp
USER node
ENV HERMES_IMAGE_CACHE_DIR=/app/whatsapp/inbound/image
ENV HERMES_DOCUMENT_CACHE_DIR=/app/whatsapp/inbound/document
ENV HERMES_AUDIO_CACHE_DIR=/app/whatsapp/inbound/audio
ENV WHATSAPP_REPLY_PREFIX=""
ENV WHATSAPP_MODE=bot
ENV WHATSAPP_DM_POLICY=allowlist
ENV WHATSAPP_GROUP_POLICY=open
ENV WHATSAPP_GROUP_ALLOWED_USERS=*
EXPOSE 3001
CMD ["node", "/john-bridge/proxy.js"]
