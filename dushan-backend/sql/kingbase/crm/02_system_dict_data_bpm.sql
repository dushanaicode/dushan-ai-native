-- 由 mysql/crm/02_system_dict_data_bpm.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET standard_conforming_strings = on;

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010701, '审批状态', 'bpm_instance_status', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000010702, '审批任务状态', 'bpm_task_status', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020701, 1, '审批中', 'RUNNING', 'bpm_instance_status', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020702, 2, '已通过', 'APPROVED', 'bpm_instance_status', 1, 'success', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020703, 3, '已驳回', 'REJECTED', 'bpm_instance_status', 1, 'danger', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020704, 4, '已撤回', 'WITHDRAWN', 'bpm_instance_status', 1, 'info', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020705, 5, '已终止', 'TERMINATED', 'bpm_instance_status', 1, 'warning', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020711, 1, '待处理', 'PENDING', 'bpm_task_status', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020712, 2, '已同意', 'APPROVED', 'bpm_task_status', 1, 'success', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020713, 3, '已驳回', 'REJECTED', 'bpm_task_status', 1, 'danger', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE),
(10200000020714, 4, '已取消', 'CANCELLED', 'bpm_task_status', 1, 'info', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE);

SELECT setval(pg_get_serial_sequence('system_dict_data', 'id'), MAX(id), true) FROM system_dict_data;

SELECT setval(pg_get_serial_sequence('system_dict_type', 'id'), MAX(id), true) FROM system_dict_type;
