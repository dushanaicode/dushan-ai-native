#!/bin/sh
# 校验并规范化 NATIVE_PUBLIC_ORIGIN 与 NATIVE_HSTS_MAX_AGE，导出统一的规范 HTTPS 来源与可信主机名。

resolve_https_origin() {
    if [ -z "${NATIVE_PUBLIC_ORIGIN:-}" ]; then
        echo "NATIVE_PUBLIC_ORIGIN 不能为空，必须设置为实际 HTTPS 公开源" >&2
        return 1
    fi
    if [ -z "${NATIVE_HSTS_MAX_AGE:-}" ]; then
        echo "NATIVE_HSTS_MAX_AGE 不能为空，必须为非负整数" >&2
        return 1
    fi
    case "$NATIVE_HSTS_MAX_AGE" in
        *[!0-9]*)
            echo "NATIVE_HSTS_MAX_AGE 必须为非负整数：${NATIVE_HSTS_MAX_AGE}" >&2
            return 1
            ;;
    esac

    _native_rc=0
    _native_parsed=$(LC_ALL=C NATIVE_PUBLIC_ORIGIN="$NATIVE_PUBLIC_ORIGIN" awk '
        function fail(msg) {
            print "NATIVE_PUBLIC_ORIGIN 非法：" msg
            exit 1
        }
        function check_raw_chars(s,    allowed, i, ch) {
            allowed = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.:/[]-"
            for (i = 1; i <= length(s); i++) {
                ch = substr(s, i, 1)
                if (index(allowed, ch) == 0) {
                    if (ch >= "\200") {
                        fail("包含非 ASCII 字符，国际化域名请先转换为 Punycode（xn--...）形式")
                    }
                    fail("包含非法字符、空白、查询串、片段或凭据")
                }
            }
        }
        function hex_to_int(s,    i, ch, idx, val) {
            val = 0
            for (i = 1; i <= length(s); i++) {
                ch = substr(s, i, 1)
                idx = index("0123456789abcdef", ch)
                if (idx == 0) {
                    return -1
                }
                val = val * 16 + (idx - 1)
            }
            return val
        }
        function is_valid_ipv4(s,    n, parts, i, num) {
            n = split(s, parts, ".")
            if (n != 4) {
                return 0
            }
            for (i = 1; i <= 4; i++) {
                if (parts[i] !~ /^(0|[1-9][0-9]*)$/) {
                    return 0
                }
                num = parts[i] + 0
                if (num < 0 || num > 255) {
                    return 0
                }
            }
            return 1
        }
        function canonicalize_ipv6(body,    n_dd, dd, left_str, right_str, left_n, right_n, l_arr, r_arr, right_groups, i, groups, g_count, v, ipv4_parts, fill, best_start, best_len, cur_start, cur_len, out) {
            if (body == "" || index(body, ":") == 0 || index(body, ":::") > 0) {
                return ""
            }
            if (body !~ /^[0-9a-f:.]+$/) {
                return ""
            }
            n_dd = split(body, dd, "::")
            if (n_dd > 2) {
                return ""
            }
            left_str = dd[1]
            right_str = (n_dd == 2 ? dd[2] : "")
            if (index(left_str, ".") > 0 && n_dd == 2 && right_str != "") {
                return ""
            }

            left_n = 0
            if (left_str != "") {
                if (substr(left_str, 1, 1) == ":" || substr(left_str, length(left_str), 1) == ":") {
                    return ""
                }
                left_n = split(left_str, l_arr, ":")
            }
            right_n = 0
            if (right_str != "") {
                if (substr(right_str, 1, 1) == ":" || substr(right_str, length(right_str), 1) == ":") {
                    return ""
                }
                right_n = split(right_str, r_arr, ":")
            }

            g_count = 0
            for (i = 1; i <= left_n; i++) {
                if (index(l_arr[i], ".") > 0) {
                    if (i != left_n || n_dd == 2 || !is_valid_ipv4(l_arr[i])) {
                        return ""
                    }
                    split(l_arr[i], ipv4_parts, ".")
                    groups[++g_count] = (ipv4_parts[1] + 0) * 256 + (ipv4_parts[2] + 0)
                    groups[++g_count] = (ipv4_parts[3] + 0) * 256 + (ipv4_parts[4] + 0)
                } else {
                    if (length(l_arr[i]) < 1 || length(l_arr[i]) > 4) {
                        return ""
                    }
                    v = hex_to_int(l_arr[i])
                    if (v < 0) {
                        return ""
                    }
                    groups[++g_count] = v
                }
            }

            if (n_dd == 2) {
                right_groups = 0
                for (i = 1; i <= right_n; i++) {
                    if (index(r_arr[i], ".") > 0) {
                        if (i != right_n || !is_valid_ipv4(r_arr[i])) {
                            return ""
                        }
                        right_groups += 2
                    } else {
                        if (length(r_arr[i]) < 1 || length(r_arr[i]) > 4) {
                            return ""
                        }
                        if (hex_to_int(r_arr[i]) < 0) {
                            return ""
                        }
                        right_groups += 1
                    }
                }
                fill = 8 - g_count - right_groups
                if (fill < 1) {
                    return ""
                }
                for (i = 1; i <= fill; i++) {
                    groups[++g_count] = 0
                }
                for (i = 1; i <= right_n; i++) {
                    if (index(r_arr[i], ".") > 0) {
                        split(r_arr[i], ipv4_parts, ".")
                        groups[++g_count] = (ipv4_parts[1] + 0) * 256 + (ipv4_parts[2] + 0)
                        groups[++g_count] = (ipv4_parts[3] + 0) * 256 + (ipv4_parts[4] + 0)
                    } else {
                        groups[++g_count] = hex_to_int(r_arr[i])
                    }
                }
            }

            if (g_count != 8) {
                return ""
            }

            best_start = 0
            best_len = 0
            cur_start = 0
            cur_len = 0
            for (i = 1; i <= 8; i++) {
                if (groups[i] == 0) {
                    if (cur_len == 0) {
                        cur_start = i
                    }
                    cur_len++
                    if (cur_len > best_len) {
                        best_start = cur_start
                        best_len = cur_len
                    }
                } else {
                    cur_len = 0
                }
            }
            if (best_len < 2) {
                best_start = 0
                best_len = 0
            }

            out = ""
            i = 1
            while (i <= 8) {
                if (i == best_start) {
                    out = out "::"
                    i += best_len
                } else {
                    if (out != "" && substr(out, length(out), 1) != ":") {
                        out = out ":"
                    }
                    out = out sprintf("%x", groups[i])
                    i++
                }
            }
            return out
        }
        BEGIN {
            raw = ENVIRON["NATIVE_PUBLIC_ORIGIN"]
            if (raw == "") {
                fail("不能为空")
            }
            check_raw_chars(raw)
            lower = tolower(raw)
            if (substr(lower, 1, 8) != "https://") {
                fail("必须使用 https:// 协议")
            }
            rest = substr(lower, 9)
            if (rest == "") {
                fail("缺少主机名")
            }
            if (substr(rest, length(rest), 1) == "/") {
                rest = substr(rest, 1, length(rest) - 1)
            }
            if (rest == "" || index(rest, "/") > 0) {
                fail("不得包含路径")
            }

            port_str = ""
            if (substr(rest, 1, 1) == "[") {
                close_idx = index(rest, "]")
                if (close_idx <= 2) {
                    fail("IPv6 主机格式非法")
                }
                ipv6_raw = substr(rest, 2, close_idx - 2)
                tail = substr(rest, close_idx + 1)
                if (tail != "") {
                    if (substr(tail, 1, 1) != ":") {
                        fail("IPv6 主机后仅允许接端口")
                    }
                    port_str = substr(tail, 2)
                    if (port_str == "") {
                        fail("端口不能为空")
                    }
                }
                canonical_v6 = canonicalize_ipv6(ipv6_raw)
                if (canonical_v6 == "") {
                    fail("IPv6 主机地址非法")
                }
                host_part = "[" canonical_v6 "]"
                server_name = host_part
            } else {
                if (index(rest, "[") > 0 || index(rest, "]") > 0) {
                    fail("主机名包含非法括号")
                }
                colon_idx = index(rest, ":")
                if (colon_idx > 0) {
                    host = substr(rest, 1, colon_idx - 1)
                    port_str = substr(rest, colon_idx + 1)
                    if (index(port_str, ":") > 0) {
                        fail("主机名包含多余冒号")
                    }
                    if (port_str == "") {
                        fail("端口不能为空")
                    }
                } else {
                    host = rest
                }
                if (length(host) < 1 || length(host) > 253) {
                    fail("主机名长度非法")
                }
                n_labels = split(host, labels, ".")
                for (i = 1; i <= n_labels; i++) {
                    lbl = labels[i]
                    if (length(lbl) < 1 || length(lbl) > 63) {
                        fail("主机名标签长度非法")
                    }
                    if (lbl !~ /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/) {
                        fail("主机名格式非法")
                    }
                }
                if (host ~ /^[0-9.]+$/) {
                    if (!is_valid_ipv4(host)) {
                        fail("IPv4 主机地址非法")
                    }
                } else {
                    last_label = labels[n_labels]
                    if (last_label ~ /^[0-9]+$/) {
                        fail("主机名末级标签不得为纯数字")
                    }
                    if (last_label ~ /^0x[0-9a-f]*$/) {
                        fail("主机名末级标签不得为十六进制数字格式")
                    }
                }
                host_part = host
                server_name = host
            }

            port_suffix = ""
            if (port_str != "") {
                if (port_str !~ /^[0-9]+$/) {
                    fail("端口必须为数字")
                }
                sub(/^0+/, "", port_str)
                if (port_str == "" || length(port_str) > 5) {
                    fail("端口必须在 1～65535 之间")
                }
                port_num = port_str + 0
                if (port_num < 1 || port_num > 65535) {
                    fail("端口必须在 1～65535 之间")
                }
                if (port_num != 443) {
                    port_suffix = ":" port_num
                }
            }

            origin = "https://" host_part port_suffix
            if (length(origin) + 12 > 255) {
                fail("来源过长，拼接默认图标路径后超过 255 字符上限")
            }
            print origin
            print server_name
        }
    ') || _native_rc=$?
    if [ "$_native_rc" -ne 0 ]; then
        if [ -n "$_native_parsed" ]; then
            printf '%s\n' "$_native_parsed" >&2
        else
            echo "NATIVE_PUBLIC_ORIGIN 校验异常退出（exit=${_native_rc}）" >&2
        fi
        return 1
    fi

    NATIVE_PUBLIC_ORIGIN=$(printf '%s\n' "$_native_parsed" | sed -n '1p')
    NATIVE_SERVER_NAME=$(printf '%s\n' "$_native_parsed" | sed -n '2p')
}
