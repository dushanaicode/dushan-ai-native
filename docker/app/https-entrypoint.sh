#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "${SCRIPT_DIR}/https-origin.sh"

resolve_https_origin
case "${NATIVE_IM_WS_MODE-}" in
    direct) test ! -e /etc/nginx/conf.d/im-internal.conf ;;
    gateway) test -s /etc/nginx/conf.d/im-internal.conf ;;
    *) echo "NATIVE_IM_WS_MODE invalid" >&2; exit 1 ;;
esac
echo "IM mode=$NATIVE_IM_WS_MODE audiences=im,im-service,im-member"
export NATIVE_PUBLIC_ORIGIN NATIVE_SERVER_NAME NATIVE_HSTS_MAX_AGE

exec /docker-entrypoint.sh "$@"
