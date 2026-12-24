#!/bin/sh
# 仅在九模块建表、种子与首次初始化全部校验通过后写入就绪标记；缺件或半初始化卷不得变为健康实例。
(
    set -eu
    MYSQL_PWD="${MYSQL_PASSWORD:?MYSQL_PASSWORD is required}"
    export MYSQL_PWD
    check_sql="SELECT CASE WHEN
        (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE') >= 109
        AND EXISTS (SELECT 1 FROM system_users WHERE id = 10100000010001 AND status = 1 AND password <> '!UNINITIALIZED!' AND deleted = 0)
        AND EXISTS (SELECT 1 FROM infra_file_config WHERE id = 10300000040001 AND deleted = 0)
        AND (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' AND table_name IN ('crm_customer', 'crm_contact', 'crm_follow_up', 'crm_receivable')) = 4
        AND (SELECT COUNT(*) FROM system_menu WHERE (id = 10000000300001 OR id BETWEEN 10000000300101 AND 10000000300112) AND deleted = 0) = 13
        AND (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' AND table_name IN ('im_conversation', 'im_participant', 'im_message', 'im_config', 'im_service_session', 'im_reception', 'im_service_event', 'im_agent_state')) = 8
        AND (SELECT COUNT(*) FROM system_menu WHERE id IN (10000000400001, 10000000400101, 10000000400102, 10000000400201, 10000000400202, 10000000400301, 10000000400302, 10000000400303) AND deleted = 0) = 8
        AND EXISTS (SELECT 1 FROM infra_job WHERE id = 10500000050001 AND handler_name = 'im.service.dispatch' AND deleted = 0)
        AND EXISTS (SELECT 1 FROM im_config WHERE id = 10500000020001 AND deleted = 0 AND BINARY assignment_mode IN ('claim', 'auto') AND max_concurrent_per_agent BETWEEN 1 AND 100 AND version >= 1 AND dispatch_no >= 0)
        AND (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' AND table_name IN ('product_sku', 'trade_order', 'trade_order_log', 'trade_refund')) = 4
        AND (SELECT COUNT(*) FROM system_menu WHERE id BETWEEN 10000000800001 AND 10000000800203 AND deleted = 0) = 12
        AND (SELECT COUNT(*) FROM infra_config_data WHERE type_id = 10800000010001 AND \`key\` IN ('trade.auto_receive_days', 'trade.self_refund_days') AND deleted = 0) = 2
        AND (SELECT COUNT(*) FROM infra_job WHERE handler_name IN ('trade.order.reconcile', 'trade.order.receive') AND status = 1 AND deleted = 0) = 2
        AND EXISTS (SELECT 1 FROM pay_app WHERE id = 10800000020001 AND app_code = 'TRADE' AND status = 0 AND deleted = 0)
        AND NOT EXISTS (SELECT 1 FROM pay_channel WHERE app_id = 10800000020001)
        AND (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' AND table_name IN ('ai_provider', 'ai_tool_policy', 'ai_model', 'ai_conversation', 'ai_message', 'ai_usage', 'ai_action')) = 7
        AND EXISTS (SELECT 1 FROM ai_tool_policy WHERE scope_code = 'admin' AND version = 1 AND grants_json = '[]' AND deleted = 0)
        AND (SELECT COUNT(*) FROM infra_config_data WHERE type_id = 10900000020001 AND deleted = 0) = 12
        AND EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021001 AND value = 'true' AND deleted = 0)
        AND EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021002 AND value = 'read_only' AND deleted = 0)
        AND (SELECT COUNT(*) FROM system_menu WHERE id BETWEEN 10000000900001 AND 10000000900402 AND deleted = 0) = 19
        AND (SELECT COUNT(*) FROM system_dict_type WHERE id BETWEEN 10900000010001 AND 10900000010006 AND deleted = 0) = 6
        AND (SELECT COUNT(*) FROM system_dict_data WHERE id BETWEEN 10900000011001 AND 10900000011503 AND deleted = 0) = 26
        AND EXISTS (SELECT 1 FROM member_config WHERE deleted = 0)
        AND EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id = 'default' AND status = 1 AND secret <> '!UNINITIALIZED!' AND deleted = 0)
        AND EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id = 'member' AND status = 1 AND secret <> '!UNINITIALIZED!' AND deleted = 0)
        THEN 1 ELSE 0 END;"
    result="$(mysql -u "${MYSQL_USER:?MYSQL_USER is required}" "${MYSQL_DATABASE:?MYSQL_DATABASE is required}" -Nse "$check_sql")"
    if [ "$result" != "1" ]; then
        echo "MySQL 初始化校验失败：缺少九模块建表、核心种子或首次初始化凭据" >&2
        exit 1
    fi
    touch /var/lib/mysql/.native-initialized
)
