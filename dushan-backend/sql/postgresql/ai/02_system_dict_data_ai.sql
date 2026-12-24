-- 由 mysql/ai/02_system_dict_data_ai.sql 生成；请修改 MySQL 源文件后重新生成。

-- 停写后按固定 ID 补充缺失记录，不覆盖已保存的配置。

SET standard_conforming_strings = on;

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010001, 'AI 运行模式', 'ai_mode', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010001);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010002, 'AI 接口读写类型', 'ai_tool_effect', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010002);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010003, 'AI 接口建议', 'ai_tool_advice', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010003);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010004, 'AI 操作状态', 'ai_action_state', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010004);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010005, 'AI 对话轮次状态', 'ai_turn_state', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010005);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000010006, 'AI 用量计量方式', 'ai_usage_meter', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_type WHERE id = 10900000010006);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011001, 1, '只读', 'read_only', 'ai_mode', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011001);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011002, 2, '读写', 'read_write', 'ai_mode', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011002);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011101, 1, '读', 'read', 'ai_tool_effect', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011101);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011102, 2, '写', 'write', 'ai_tool_effect', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011102);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011201, 1, '推荐', 'recommended', 'ai_tool_advice', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011201);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011202, 2, '按需开启', 'optional', 'ai_tool_advice', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011202);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011203, 3, '不建议开启', 'not_recommended', 'ai_tool_advice', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011203);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011204, 4, '锁定', 'locked', 'ai_tool_advice', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011204);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011301, 1, '待确认', 'pending', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011301);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011302, 2, '执行中', 'executing', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011302);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011303, 3, '已拒绝', 'rejected', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011303);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011304, 4, '已过期', 'expired', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011304);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011305, 5, '已成功', 'succeeded', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011305);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011306, 6, '未执行', 'not_executed', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011306);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011307, 7, '已回滚', 'rolled_back', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011307);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011308, 8, '待核实', 'unknown', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011308);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011309, 9, '未成功', 'failed', 'ai_action_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011309);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011401, 1, '进行中', 'running', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011401);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011402, 2, '待确认', 'waiting', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011402);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011403, 3, '已完成', 'completed', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011403);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011404, 4, '失败', 'failed', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011404);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011405, 5, '已取消', 'cancelled', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011405);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011406, 6, '待核实', 'unknown', 'ai_turn_state', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011406);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011501, 1, '实际', 'actual', 'ai_usage_meter', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011501);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011502, 2, '估算', 'estimated', 'ai_usage_meter', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011502);

INSERT INTO system_dict_data (id, sort, label, value, dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000011503, 3, '未知', 'unknown', 'ai_usage_meter', 1, 'primary', NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM system_dict_data WHERE id = 10900000011503);

SELECT setval(pg_get_serial_sequence('system_dict_data', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('system_dict_data', 'id'))), true) FROM system_dict_data;

SELECT setval(pg_get_serial_sequence('system_dict_type', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('system_dict_type', 'id'))), true) FROM system_dict_type;
