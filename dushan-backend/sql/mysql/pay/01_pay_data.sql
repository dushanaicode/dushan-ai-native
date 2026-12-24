SET NAMES utf8mb4;

SET time_zone = '+00:00';

INSERT IGNORE INTO `pay_app` (`id`, `app_code`, `name`, `status`, `version`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10600000020001, 'DEMO', '示例订单 / Demo orders', 0, 1, 'system', NOW(), 'system', NOW(), b'0');

INSERT IGNORE INTO `infra_job` (`id`, `name`, `status`, `handler_name`, `handler_param`, `cron_expression`, `retry_count`, `retry_interval`, `monitor_timeout`, `creator`, `create_time`, `updater`, `update_time`, `deleted`, `parameters`, `revision`, `effective_at`, `max_instances`, `timeout_seconds`, `retry_backoff`, `stop_after_failure`) VALUES
(10600000050001, '核对支付订单 / Reconcile payments', 1, 'pay.order.sync', '{}', '* * * * *', 0, 0, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0),
(10600000050002, '核对退款 / Reconcile refunds', 1, 'pay.refund.sync', '{}', '* * * * *', 0, 0, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0),
(10600000050003, '派发支付通知 / Dispatch payment events', 1, 'pay.notice.dispatch', '{}', '* * * * *', 0, 0, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0);
