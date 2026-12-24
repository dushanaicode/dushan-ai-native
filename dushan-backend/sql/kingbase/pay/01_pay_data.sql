-- 由 mysql/pay/01_pay_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET standard_conforming_strings = on;

INSERT INTO pay_app (id, app_code, name, status, version, creator, create_time, updater, update_time, deleted) VALUES
(10600000020001, 'DEMO', '示例订单 / Demo orders', 0, 1, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10600000050001, '核对支付订单 / Reconcile payments', 1, 'pay.order.sync', '{}', '* * * * *', 0, 0, 60000, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, '{}', 'seed-1', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 1, 300, 1, FALSE),
(10600000050002, '核对退款 / Reconcile refunds', 1, 'pay.refund.sync', '{}', '* * * * *', 0, 0, 60000, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, '{}', 'seed-1', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 1, 300, 1, FALSE),
(10600000050003, '派发支付通知 / Dispatch payment events', 1, 'pay.notice.dispatch', '{}', '* * * * *', 0, 0, 60000, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, '{}', 'seed-1', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 1, 300, 1, FALSE);

SELECT setval(pg_get_serial_sequence('infra_job', 'id'), MAX(id), true) FROM infra_job;

SELECT setval(pg_get_serial_sequence('pay_app', 'id'), MAX(id), true) FROM pay_app;
