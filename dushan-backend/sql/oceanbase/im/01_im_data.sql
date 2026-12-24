SET NAMES utf8mb4;

SET time_zone = '+00:00';

INSERT IGNORE INTO `im_config` (`id`, `assignment_mode`, `max_concurrent_per_agent`, `version`, `dispatch_no`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10500000020001, 'claim', 3, 1, 0, 'system', NOW(), 'system', NOW(), b'0');

INSERT IGNORE INTO `infra_job` (`id`, `name`, `status`, `handler_name`, `handler_param`, `cron_expression`, `retry_count`, `retry_interval`, `monitor_timeout`, `creator`, `create_time`, `updater`, `update_time`, `deleted`, `parameters`, `revision`, `effective_at`, `max_instances`, `timeout_seconds`, `retry_backoff`, `stop_after_failure`) VALUES
(10500000050001, '客服在岗清理与排队续办 / Check agent shifts and resume the queue', 1, 'im.service.dispatch', '{}', '* * * * *', 3, 5000, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0);
