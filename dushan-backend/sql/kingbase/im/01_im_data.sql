-- 由 mysql/im/01_im_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET standard_conforming_strings = on;

INSERT INTO im_config (id, assignment_mode, max_concurrent_per_agent, version, dispatch_no, creator, create_time, updater, update_time, deleted) VALUES
(10500000020001, 'claim', 3, 1, 0, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10500000050001, '客服在岗清理与排队续办 / Check agent shifts and resume the queue', 1, 'im.service.dispatch', '{}', '* * * * *', 3, 5000, 60000, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, '{}', 'seed-1', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 1, 300, 1, FALSE);

SELECT setval(pg_get_serial_sequence('infra_job', 'id'), MAX(id), true) FROM infra_job;
