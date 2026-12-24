FROM node:24.16.0-slim@sha256:2c87ef9bd3c6a3bd4b472b4bec2ce9d16354b0c574f736c476489d09f560a203 AS builder
WORKDIR /app/dushan-frontend
ENV TMPDIR=/app/Temp TMP=/app/Temp TEMP=/app/Temp \
    NPM_CONFIG_CACHE=/app/Temp/npm COREPACK_HOME=/app/Temp/corepack

ARG VITE_WEBSOCKET_ENABLED=false
ARG VITE_APP_QR_LOGIN_ORIGIN=
ARG VITE_DOC_SITE_URL=
ENV VITE_WEBSOCKET_ENABLED=${VITE_WEBSOCKET_ENABLED}
ENV VITE_APP_QR_LOGIN_ORIGIN=${VITE_APP_QR_LOGIN_ORIGIN}
ENV VITE_DOC_SITE_URL=${VITE_DOC_SITE_URL}

# --max-old-space-size
ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"
ENV NODE_OPTIONS=--max-old-space-size=8192
ENV TZ=Asia/Shanghai
ENV CI=true

# 启用 corepack，按 package.json 的 packageManager 字段使用锁定的 pnpm 版本
RUN mkdir -p /app/Temp && npm i -g corepack && corepack enable

# 复制仓库根两份许可文件到前端工作区父目录 /app/，供 vite 许可插件与最终静态产物使用
COPY LICENSE THIRD-PARTY-NOTICES /app/
COPY dushan-frontend /app/dushan-frontend

# 安装依赖（锁文件冻结，不新增或升级任何包）
RUN --mount=type=cache,id=pnpm,target=/app/Temp/pnpm pnpm install --store-dir=/app/Temp/pnpm --frozen-lockfile
# 只构建 web-ele 及其 workspace 依赖，不再构建 playground 与其余四个应用。逐包构建，降低内存峰值，让 4 GB 内存的服务器也能完成构建。
RUN pnpm run build:ele --concurrency=1

RUN echo "Builder Success 🎉"

FROM nginx:1.28.3-alpine@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236 AS production

# 复制 web-ele 构建产物与项目自有许可，并核验两份许可文件均非空就位
COPY --from=builder /app/dushan-frontend/apps/web-ele/dist /usr/share/nginx/html
COPY --from=builder /app/LICENSE /usr/share/nginx/html/LICENSE
RUN test -f /usr/share/nginx/html/LICENSE \
    && test -s /usr/share/nginx/html/LICENSE \
    && test -f /usr/share/nginx/html/THIRD_PARTY_LICENSES.txt \
    && test -s /usr/share/nginx/html/THIRD_PARTY_LICENSES.txt

# 后端地址由容器启动时的 API_UPSTREAM 环境变量注入（官方 nginx 镜像的 templates + envsubst
# 机制），只替换上游和 IM 模式，避免 nginx 自身的 $host、$http_upgrade 等运行时变量被提前替换。
# 入口脚本按文件名顺序执行，05 号检查早于模板渲染；未设置或为空时容器直接退出，不使用猜测地址。
ENV NGINX_ENVSUBST_FILTER="^(API_UPSTREAM|NATIVE_IM_WS_MODE)$"
COPY --from=builder --chmod=755 /app/dushan-frontend/scripts/deploy/05-require-api-upstream.sh /docker-entrypoint.d/05-require-api-upstream.sh
COPY --from=builder /app/dushan-frontend/scripts/deploy/default.conf.template /etc/nginx/templates/default.conf.template

EXPOSE 8080

# 启动 nginx
CMD ["nginx", "-g", "daemon off;"]
