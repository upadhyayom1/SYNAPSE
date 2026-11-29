FROM node:22-bookworm-slim

ENV NODE_ENV=development

WORKDIR /app

COPY --chown=node:node package.json package-lock.json ./

RUN mkdir -p /app && chown -R node:node /app

USER node

RUN npm ci --no-audit --no-fund && mkdir -p /app/node_modules/.vite

COPY --chown=node:node index.html metadata.json tsconfig.json vite.config.ts ./
COPY --chown=node:node public ./public
COPY --chown=node:node src ./src

EXPOSE 3000

CMD ["./node_modules/.bin/vite", "--host", "0.0.0.0", "--port", "3000"]
