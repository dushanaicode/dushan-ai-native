#!/bin/sh
# 在部署 shell 中导出配置。同一模式决定覆盖文件、后端、网关和代理。
set -eu
cd "$(dirname "$0")"

fail() {
    echo "IM startup failed / IM 启动失败 ($1)" >&2
    exit 1
}

# 挂载文件变化不会触发 Compose 自动重建。让后端重新读配置，入口重新解析后端地址。
# 仅显式重建应用服务，MySQL 和 Redis 仍按依赖启动。
start_app() {
    set -- "$@" up -d --build --force-recreate --wait --wait-timeout 60
    if [ "$NATIVE_IM_WS_MODE" = gateway ]; then set -- "$@" --scale "gateway=$replicas"; fi
    set -- "$@" backend frontend
    if [ "$entry" = https ]; then set -- "$@" https; fi
    if [ "$NATIVE_IM_WS_MODE" = gateway ]; then set -- "$@" gateway; fi
    docker compose "$@"
}

# ps --all 也会列出 compose run 容器。保留停机的正式副本，拒绝仍在运行的额外网关。
gateway_ids() {
    candidates=$(docker compose "$@" ps --all --quiet gateway) || fail gateway_list
    [ -n "$candidates" ] || return 0
    rows=$(docker inspect --format '{{.Id}} {{index .Config.Labels "com.docker.compose.oneoff"}} {{.State.Status}}' $candidates) \
        || fail gateway_inspect
    printf '%s\n' "$rows" | while read -r id oneoff state; do
        case "$oneoff:$state" in
            False:*|false:*) echo "$id" ;;
            True:exited|true:exited) ;;
            *) fail "unexpected_gateway: $id $state" ;;
        esac
    done
}

check_gateways() {
    ids=$(gateway_ids "$@")
    # --wait 失败也要逐一报告，不能让默认的 exec 只检查第一台。
    failed=
    for id in $ids; do
        docker exec "$id" dushan-gateway probe || failed="$failed $id"
    done
    count=$(printf '%s\n' "$ids" | wc -w)
    if [ "$count" -ne "$replicas" ]; then failed="$failed expected=$replicas actual=$count"; fi

    # 每个正式副本在默认私网中对应一条 ID=地址。比较整对，忽略枚举顺序。
    peers=
    if [ -n "$ids" ]; then
        peers=$(docker inspect --format '{{.Id}}={{range .NetworkSettings.Networks}}{{.IPAddress}}:8080{{end}}' $ids) \
            || fail "gateway_addresses: $ids"
    fi
    if [ -n "$initial" ] && [ "$peers" != "$initial" ]; then
        for peer in $initial; do
            printf '%s\n' "$peers" | grep -Fxq "$peer" || failed="$failed removed=$peer"
        done
        for peer in $peers; do
            printf '%s\n' "$initial" | grep -Fxq "$peer" || failed="$failed added=$peer"
        done
    fi
    [ -z "$failed" ] || fail "gateway_ready:$failed"
}

check_direct() {
    # 省略覆盖文件不会关停旧网关，含健康检查失败或正在重启的实例。
    actual=$(docker compose "$@" ps --all --orphans --format '{{.Service}} {{.ID}} {{.State}}') || fail compose_ps
    active=$(printf '%s\n' "$actual" | awk '$1 == "gateway" && $NF != "exited"')
    [ -z "$active" ] || fail "stop_gateway_before_direct: $active"
}

case "${NATIVE_IM_WS_MODE-}" in
    direct|gateway) ;;
    *) fail NATIVE_IM_WS_MODE ;;
esac
[ -n "${NATIVE_PUBLIC_ORIGIN-}" ] || fail NATIVE_PUBLIC_ORIGIN
# 首次准备和每次启动共用同一套来源规则。先规范化，再交给 Compose 插值。
NATIVE_PUBLIC_ORIGIN=$(cd .. && python3 -B -c '
import os
from prepare import Prepare

try:
    print(Prepare._validate_origin(os.environ["NATIVE_PUBLIC_ORIGIN"]), end="")
except ValueError:
    raise SystemExit(1) from None
') || fail NATIVE_PUBLIC_ORIGIN
export NATIVE_PUBLIC_ORIGIN
set -- -f compose.yaml
case "$NATIVE_PUBLIC_ORIGIN" in
    https://*) set -- "$@" -f compose.https.yaml; entry=https ;;
    http://*) [ "$NATIVE_IM_WS_MODE" = direct ] || fail NATIVE_PUBLIC_ORIGIN
              entry=frontend ;;
    *) fail NATIVE_PUBLIC_ORIGIN ;;
esac
if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
    set -- "$@" -f compose.gateway.yaml
fi

services=$(docker compose "$@" config --services)
echo "$services" | grep -qx "$entry" || fail "$entry"
if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
    for service in gateway https backend frontend redis; do
        echo "$services" | grep -qx "$service" || fail "$service"
    done
    # 保持运维用 up --scale 选定的规模。首次安装只有一个副本。
    previous=$(gateway_ids "$@")
    replicas=$(printf '%s\n' "$previous" | wc -w)
    if [ "$replicas" -eq 0 ]; then replicas=1; fi
else
    echo "$services" | grep -qx gateway && fail unexpected_gateway
    check_direct "$@"
fi

started=yes
start_app "$@" || started=no
if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
    initial=
    check_gateways "$@"
    initial=$peers
    targets=$(printf '%s\n' "$initial" | awk -F= '{print $2}')
fi
[ "$started" = yes ] || fail compose

# 用后端自身的配置解析器合并应用文件、环境配置和环境变量。只比较实际允许的网页源。
docker compose "$@" exec -T backend python -B -c '
import os
import sys
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_websocket.public import WebSocketSettings

provider = BootstrapConfigProvider.load(os.environ["DUSHAN_CONFIG_DIR"])
ws = ConfigProvider.resolve_model(provider, WebSocketSettings)
if not ws.enabled or sys.argv[1] not in ws.allowed_origins:
    raise SystemExit(1)
' "$NATIVE_PUBLIC_ORIGIN" || fail websocket.allowed_origins

# 核对渲染结果和每种受众实际到达的地址。单独的 403 也可能由代理在转发前产生。
frontend=$(docker compose "$@" exec -T frontend nginx -T)
echo "$frontend" | grep -Fq "map \"$NATIVE_IM_WS_MODE:\$ws_group\" \$ws_allowed" || fail frontend_mode
echo "$frontend" | grep -Fq 'proxy_pass http://backend:48080;' || fail frontend_upstream
if [ "$entry" = https ]; then
    https=$(docker compose "$@" exec -T https nginx -T)
    echo "$https" | grep -Fq "map \"$NATIVE_IM_WS_MODE:\$ws_group\" \$ws_upstream" || fail https_mode
    echo "$https" | grep -Fq 'proxy_pass http://$ws_upstream;' || fail https_upstream
    if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
        echo "$https" | grep -Fq 'zone im_gateway ' || fail gateway_zone
        echo "$https" | grep -Fq 'resolver 127.0.0.11 ' || fail gateway_dns
        echo "$https" | grep -Fq 'server gateway:8080 resolve;' || fail gateway_upstream
    fi
fi

if [ "$NATIVE_IM_WS_MODE" = direct ]; then
    address=$(docker compose "$@" exec -T "$entry" getent hosts backend) || fail backend_dns
    ip=$(printf '%s\n' "$address" | awk 'NR == 1 { print $1 }')
    [ -n "$ip" ] || fail backend_dns
    targets="$ip:48080"
fi

check_handshakes() {
    set -- "$@" exec -T "$entry" curl --noproxy '*' --max-time 5 -sS --http1.1 \
        -o /dev/null -w '%{http_code} %header{x-im-probe-target}' \
        -H 'Connection: Upgrade' -H 'Upgrade: websocket' \
        -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=='
    if [ "$entry" = https ]; then
        set -- "$@" --cacert /etc/nginx/tls/fullchain.pem --connect-to "::127.0.0.1:443"
        url=$NATIVE_PUBLIC_ORIGIN
    else
        url=http://127.0.0.1:8080
    fi
    for audience in im im-service im-member; do
        origin=$NATIVE_PUBLIC_ORIGIN
        if [ "$audience" = im-member ]; then
            origin=http://tauri.localhost
        fi
        # DNS 记录可能仍未生效。仅对 503 使用新的无效票，绝不重试真实票。
        for attempt in 1 2 3 4 5 6; do
            result=$(docker compose "$@" -H "Origin: $origin" \
                "$url/api/ws?audience=$audience&ticket=invalid_startup_probe_${audience}_$attempt") \
                || fail "${audience}_handshake"
            case "$result" in
                "403 "?*)
                    printf '%s\n' "$targets" | grep -Fxq -- "${result#403 }" || fail "${audience}_route"
                    break ;;
                "503 "*) [ "$attempt" -lt 6 ] || fail "${audience}_unavailable"; sleep 1 ;;
                *) fail "${audience}_route" ;;
            esac
        done
    done
}

check_handshakes "$@"
if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
    check_gateways "$@"
else
    check_direct "$@"
fi
echo "IM ready / IM 就绪 mode=$NATIVE_IM_WS_MODE audiences=im,im-service,im-member"
