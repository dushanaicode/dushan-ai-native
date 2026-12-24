#!/usr/bin/env bash
set -euo pipefail

if [[ $# -gt 1 ]]; then
    echo "Error: expected at most one argument (image tag)" >&2
    exit 1
fi

if [[ $# -eq 1 ]]; then
    IMAGE_NAME="$1"
    if [[ -z "${IMAGE_NAME}" ]]; then
        echo "Error: image tag must not be empty" >&2
        exit 1
    fi
else
    IMAGE_NAME="dushan-web"
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd -- "${SCRIPT_DIR}/../../.." && pwd)

echo "Info: Building docker image '${IMAGE_NAME}'"
# Dockerfile 在镜像内部执行 pnpm install --frozen-lockfile，宿主机无需预先安装依赖。
# 构建上下文统一取仓库根目录（由同目录 Dockerfile.dockerignore 收窄为前端必需输入与两份根许可文件），
# 从任意工作目录执行保持一致。
# 本脚本只负责构建镜像，不停止或删除既有容器与镜像；日志输出交给调用方收集。
# 需要实时功能时给 docker build 加 --build-arg VITE_WEBSOCKET_ENABLED=true，direct 与 gateway 的含义见仓库根目录下的 dushan-gateway/README.md。
docker build "${REPO_ROOT}" -f "${SCRIPT_DIR}/Dockerfile" -t "${IMAGE_NAME}"

echo "Docker image '${IMAGE_NAME}' built successfully."
echo "Deploy explicitly when ready, for example:"
echo "  docker run -d -p 8010:8080 -e API_UPSTREAM=http://<backend-host>:<port> -e NATIVE_IM_WS_MODE=direct --name ${IMAGE_NAME} ${IMAGE_NAME}"
