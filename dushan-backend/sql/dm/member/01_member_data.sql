-- 由 mysql/member/01_member_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_oauth2_client ON;

INSERT INTO system_oauth2_client (id, client_id, secret, name, logo, description, status, user_type, access_token_validity_seconds, refresh_token_validity_seconds, redirect_uris, authorized_grant_types, scopes, auto_approve_scopes, authorities, resource_ids, additional_information, creator, create_time, updater, update_time, deleted, credential_revision) VALUES
(10400000010001, 'member', '!UNINITIALIZED!', '渡山会员中心', 'https://localhost/favicon.ico', '默认会员端客户端', 0, 1, 1800, 2592000, '["http://localhost"]', '["password", "refresh_token"]', '["member.read", "member.write"]', '["member.read"]', '[]', '[]', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1);

SET IDENTITY_INSERT system_oauth2_client OFF;

SET IDENTITY_INSERT member_config ON;

INSERT INTO member_config (id, point_trade_deduct_enable, point_trade_deduct_unit_price, point_trade_deduct_max_price, point_trade_give_point, point_expire_type, point_expire_value, deletion_retention_days, creator, create_time, updater, update_time, deleted) VALUES
(10400000020001, 0, 0, 0, 0, 0, 0, 180, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT member_config OFF;

SET IDENTITY_INSERT infra_job ON;

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10400000050001, '会员积分过期清理任务', 1, 'member.point.expire', '{}', '0 1 * * *', 3, 5000, 60000, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, '{}', 'seed-1', GETUTCDATE(), 1, 300, 1, 0);

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10400000050003, '会员注销任务', 1, 'member.user.delete', '{}', '0 3 * * *', 3, 5000, 60000, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, '{}', 'seed-1', GETUTCDATE(), 1, 300, 1, 0);

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10400000050004, '注销会员保留记录清理任务', 1, 'member.user.retention.clean', '{}', '30 3 * * *', 3, 5000, 60000, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, '{}', 'seed-1', GETUTCDATE(), 1, 300, 1, 0);

INSERT INTO infra_job (id, name, status, handler_name, handler_param, cron_expression, retry_count, retry_interval, monitor_timeout, creator, create_time, updater, update_time, deleted, parameters, revision, effective_at, max_instances, timeout_seconds, retry_backoff, stop_after_failure) VALUES
(10400000050002, '会员动态分群计算任务', 1, 'member.segment.calculate', '{}', '0 2 * * *', 3, 5000, 60000, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, '{}', 'seed-1', GETUTCDATE(), 1, 300, 1, 0);

SET IDENTITY_INSERT infra_job OFF;
