#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "${SCRIPT_DIR}/https-origin.sh"

resolve_https_origin

headers_file=$(mktemp)
trap 'rm -f "$headers_file"' EXIT HUP INT TERM

header_value() {
    LC_ALL=C awk -v key="$1" '
        {
            sub(/\r$/, "")
            colon = index($0, ":")
            if (colon > 1 && tolower(substr($0, 1, colon - 1)) == key) {
                val = substr($0, colon + 1)
                sub(/^[ \t]+/, "", val)
                sub(/[ \t]+$/, "", val)
                print val
                exit
            }
        }
    ' "$2"
}

# 1. 验证 HTTP 80 端口实际返回 301，且 Location 严格使用规范化公开源并保留路径与查询串。
probe_path="/health-probe?check=1"
http_status=$(
    curl -sS -o /dev/null --max-time 3 \
        -D "$headers_file" \
        -w '%{http_code}' \
        -H "Host: ${NATIVE_SERVER_NAME}" \
        "http://127.0.0.1:80${probe_path}"
)
if [ "$http_status" != "301" ]; then
    echo "HTTPS 网关 HTTP 跳转探针失败：预期 301，实际 ${http_status}" >&2
    exit 1
fi
location=$(header_value "location" "$headers_file")
expected_location="${NATIVE_PUBLIC_ORIGIN}${probe_path}"
if [ "$location" != "$expected_location" ]; then
    echo "HTTPS 网关跳转地址不匹配：预期 ${expected_location}，实际 ${location}" >&2
    exit 1
fi

# 2. 验证 HTTPS 443 端口真实 TLS 监听、HSTS 响应头与前端入口可达。
# 容器内部回环探针仅核验本机 TLS 监听与反代链路，避免私有 CA 根证书未打包进 fullchain.pem 时误判不健康；
# 证书链信任由外部客户端与发布验收端到端核验。
tls_front_status=$(
    curl -sS -k --tlsv1.2 -o /dev/null --max-time 3 \
        -D "$headers_file" \
        -w '%{http_code}' \
        --connect-to "${NATIVE_SERVER_NAME}:443:127.0.0.1:443" \
        "https://${NATIVE_SERVER_NAME}:443/"
)
if [ "$tls_front_status" != "200" ]; then
    echo "HTTPS 网关前端探针失败：预期 200，实际 ${tls_front_status}" >&2
    exit 1
fi
expected_hsts="max-age=${NATIVE_HSTS_MAX_AGE}"
front_hsts=$(header_value "strict-transport-security" "$headers_file")
if [ "$front_hsts" != "$expected_hsts" ]; then
    echo "HTTPS 网关缺少预期 HSTS 响应头：预期 ${expected_hsts}，实际 ${front_hsts}" >&2
    exit 1
fi

# 3. 验证 HTTPS 443 端口 /app-api/ 实际代理至后端并返回 JSON，未回落到 SPA HTML。
tls_app_status=$(
    curl -sS -k --tlsv1.2 -o /dev/null --max-time 3 \
        -D "$headers_file" \
        -w '%{http_code}' \
        --connect-to "${NATIVE_SERVER_NAME}:443:127.0.0.1:443" \
        "https://${NATIVE_SERVER_NAME}:443/app-api/member/auth/password-policy"
)
if [ "$tls_app_status" != "200" ]; then
    echo "HTTPS 网关会员接口探针失败：预期 200，实际 ${tls_app_status}" >&2
    exit 1
fi
app_hsts=$(header_value "strict-transport-security" "$headers_file")
if [ "$app_hsts" != "$expected_hsts" ]; then
    echo "HTTPS 网关会员接口缺少预期 HSTS 响应头：预期 ${expected_hsts}，实际 ${app_hsts}" >&2
    exit 1
fi
app_content_type=$(header_value "content-type" "$headers_file" | LC_ALL=C tr 'A-Z' 'a-z')
case "$app_content_type" in
    application/json|application/json\;*) ;;
    *)
        echo "HTTPS 网关会员接口返回非 JSON 内容类型：${app_content_type}" >&2
        exit 1
        ;;
esac

# 无客户证书的内部监听只应拒绝连接，不依赖尚未启动的网关。
if [ "$NATIVE_IM_WS_MODE" = gateway ]; then
    status=$(curl -sS --max-time 3 --noproxy '*' --cacert /run/secrets/im-ca \
        --resolve https:8443:127.0.0.1 -o /dev/null -w '%{http_code}' \
        https://https:8443/internal/im/ws/check)
    [ "$status" = 400 ] || { echo "IM mTLS listener invalid" >&2; exit 1; }
fi
