-- 由 mysql/crm/01_bpm_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT crm_bpm_rule ON;

INSERT INTO crm_bpm_rule (id, biz_type, version, enabled, first_user_ids, threshold_fen, second_user_ids, cc_user_ids, creator, create_time, updater, update_time, deleted) VALUES
(10300000070001, 'CRM_RECEIVABLE_SETTLE', 1, 0, '[]', NULL, '[]', '[]', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT crm_bpm_rule OFF;

SET IDENTITY_INSERT system_notification_notice ON;

INSERT INTO system_notification_notice (id, code, title, content, type, user_type, channels, sms_template_code, mail_account_id, publisher, status, builtin, creator, create_time, updater, update_time, deleted) VALUES
(10100000100701, 'bpm_task_pending', '审批待办', '有新的审批待办，请查看我的待办。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_notification_notice (id, code, title, content, type, user_type, channels, sms_template_code, mail_account_id, publisher, status, builtin, creator, create_time, updater, update_time, deleted) VALUES
(10100000100702, 'bpm_result_cc', '审批结果抄送', '有新的审批结果，请查看抄送我的。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_notification_notice (id, code, title, content, type, user_type, channels, sms_template_code, mail_account_id, publisher, status, builtin, creator, create_time, updater, update_time, deleted) VALUES
(10100000100703, 'bpm_instance_result', '审批结果', '请查看我发起的。', 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_notification_notice OFF;
