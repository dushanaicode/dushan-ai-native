SET NAMES utf8mb4;

SET time_zone = '+00:00';

INSERT IGNORE INTO `system_dict_type` (`id`, `name`, `type`, `status`, `remark`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10200000010701, '审批状态', 'bpm_instance_status', 1, NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000010702, '审批任务状态', 'bpm_task_status', 1, NULL, 'system', NOW(), 'system', NOW(), 0);

INSERT IGNORE INTO `system_dict_data` (`id`, `sort`, `label`, `value`, `dict_type`, `status`, `color_type`, `remark`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10200000020701, 1, '审批中', 'RUNNING', 'bpm_instance_status', 1, 'primary', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020702, 2, '已通过', 'APPROVED', 'bpm_instance_status', 1, 'success', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020703, 3, '已驳回', 'REJECTED', 'bpm_instance_status', 1, 'danger', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020704, 4, '已撤回', 'WITHDRAWN', 'bpm_instance_status', 1, 'info', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020705, 5, '已终止', 'TERMINATED', 'bpm_instance_status', 1, 'warning', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020711, 1, '待处理', 'PENDING', 'bpm_task_status', 1, 'primary', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020712, 2, '已同意', 'APPROVED', 'bpm_task_status', 1, 'success', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020713, 3, '已驳回', 'REJECTED', 'bpm_task_status', 1, 'danger', NULL, 'system', NOW(), 'system', NOW(), 0),
(10200000020714, 4, '已取消', 'CANCELLED', 'bpm_task_status', 1, 'info', NULL, 'system', NOW(), 'system', NOW(), 0);
