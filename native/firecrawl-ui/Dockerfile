FROM node:22-bookworm-slim
WORKDIR /app
COPY --chown=node:node server.mjs index.html app.js style.css font.ttf FONT-LICENSE.txt ./
ENV HOST=0.0.0.0 PORT=3102 DATA_DIR=/data
RUN mkdir /data && chown node:node /data
USER node
EXPOSE 3102
CMD ["node", "server.mjs"]
