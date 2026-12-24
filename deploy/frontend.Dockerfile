# 前端镜像：pnpm 构建 → nginx 托管 SPA（/api 反代 backend）
FROM node:24-slim AS build
RUN corepack enable && corepack prepare pnpm@11 --activate
WORKDIR /app
COPY pnpm-workspace.yaml package.json pnpm-lock.yaml .npmrc ./
COPY frontend/package.json frontend/
COPY desktop/package.json desktop/
# 桌面客户端二进制不在前端 Web 镜像中使用，禁止 install 时下载 Electron
ENV ELECTRON_SKIP_BINARY_DOWNLOAD=1
RUN pnpm install --frozen-lockfile
COPY frontend ./frontend
RUN pnpm build

FROM nginx:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend/dist /usr/share/nginx/html
EXPOSE 80
