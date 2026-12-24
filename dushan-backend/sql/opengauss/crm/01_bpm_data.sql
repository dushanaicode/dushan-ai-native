-- 由 mysql/crm/01_bpm_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET standard_conforming_strings = on;

INSERT INTO crm_bpm_rule (id, biz_type, version, enabled, first_user_ids, threshold_fen, second_user_ids, cc_user_ids, creator, create_time, updater, update_time, deleted) VALUES
(10300000070001, 'CRM_RECEIVABLE_SETTLE', 1, FALSE, '[]', NULL, '[]', '[]', 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

INSERT INTO system_notification_notice (id, code, title, content, type, user_type, channels, sms_template_code, mail_account_id, publisher, status, builtin, creator, create_time, updater, update_time, deleted) VALUES
(10100000100701, 'bpm_task_pending', '审批待办', '有新的审批待办，请查看我的待办。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10100000100702, 'bpm_result_cc', '审批结果抄送', '有新的审批结果，请查看抄送我的。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10100000100703, 'bpm_instance_result', '审批结果', '请查看我发起的。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

SELECT setval(pg_get_serial_sequence('crm_bpm_rule', 'id'), MAX(id), true) FROM crm_bpm_rule;

SELECT setval(pg_get_serial_sequence('system_notification_notice', 'id'), MAX(id), true) FROM system_notification_notice;
