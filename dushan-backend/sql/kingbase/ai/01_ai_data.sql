-- 由 mysql/ai/01_ai_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 停写后按固定 ID 补充缺失记录，不覆盖已保存的配置。

SET standard_conforming_strings = on;

INSERT INTO ai_tool_policy (id, scope_code, version, grants_json, creator, create_time, updater, update_time, deleted)
SELECT 10900000030001, 'admin', 1, '[]', 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM ai_tool_policy WHERE id = 10900000030001);

INSERT INTO infra_config_type (id, module, name, code, status, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000020001, 'framework', 'AI 运行参数', 'ai_runtime', 1, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_type WHERE id = 10900000020001);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021001, 10900000020001, '启用 AI', 'ai.enabled', 'true', '总开关，关闭立即禁止新调用、工具和批准，仍可查状态或拒绝', 'switch', '{"activeValue":"true","inactiveValue":"false"}', 10, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021001);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021002, 10900000020001, '运行模式', 'ai.mode', 'read_only', '仅 read_only 或 read_write，申请和批准都要求读写模式', 'select', '{"options":[{"label":"只读","value":"read_only"},{"label":"读写","value":"read_write"}]}', 20, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021002);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021003, 10900000020001, '每轮模型请求上限', 'ai.max_steps', '10', '一次用户提问的模型请求总数', 'number', '{"min":1,"max":12,"step":1,"precision":0}', 30, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021003);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021004, 10900000020001, '每轮工具调用上限', 'ai.max_tool_calls', '9', '含搜索、被拒请求和提案，确认消费原调用', 'number', '{"min":1,"max":12,"step":1,"precision":0}', 40, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021004);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021005, 10900000020001, '单次输入字节上限', 'ai.max_input_bytes', '49152', '完整出站 JSON 的 UTF-8 字节，含历史、说明和工具定义', 'number', '{"min":4096,"max":262144,"step":1,"precision":0}', 50, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021005);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021006, 10900000020001, '单次输出令牌上限', 'ai.max_output_tokens', '1024', '单次生成上限，与模型自身上限取小', 'number', '{"min":64,"max":8192,"step":1,"precision":0}', 60, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021006);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021007, 10900000020001, '每轮令牌总上限', 'ai.max_total_tokens', '65536', '每次提问累计入出预算，含调用前预留', 'number', '{"min":4096,"max":524288,"step":1,"precision":0}', 70, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021007);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021008, 10900000020001, '单次装载接口上限', 'ai.tool_limit', '5', '一次搜索最多装载的业务工具数，同一次提问内按最近命中顺序最多保留该数的 2 倍', 'number', '{"min":1,"max":8,"step":1,"precision":0}', 80, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021008);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021009, 10900000020001, '单个结果字节上限', 'ai.result_bytes', '8192', '单个投影结果连同截断标志的 UTF-8 字节', 'number', '{"min":512,"max":32768,"step":1,"precision":0}', 90, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021009);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021010, 10900000020001, '对话时限（秒）', 'ai.turn_seconds', '90', '单次流请求总时限', 'number', '{"min":10,"max":300,"step":1,"precision":0}', 100, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021010);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021011, 10900000020001, '接口时限（秒）', 'ai.tool_seconds', '10', '每次内部接口执行时限，含批准后的调用', 'number', '{"min":1,"max":30,"step":1,"precision":0}', 110, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021011);

INSERT INTO infra_config_data (id, type_id, name, key, value, description, input_type, input_props, sort, visible, remark, creator, create_time, updater, update_time, deleted)
SELECT 10900000021012, 10900000020001, '确认有效期（秒）', 'ai.confirm_seconds', '300', '待确认有效期，创建时固定，仅影响新提案', 'number', '{"min":30,"max":900,"step":1,"precision":0}', 120, 0, NULL, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE
WHERE NOT EXISTS (SELECT 1 FROM infra_config_data WHERE id = 10900000021012);

SELECT setval(pg_get_serial_sequence('ai_tool_policy', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('ai_tool_policy', 'id'))), true) FROM ai_tool_policy;

SELECT setval(pg_get_serial_sequence('infra_config_data', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('infra_config_data', 'id'))), true) FROM infra_config_data;

SELECT setval(pg_get_serial_sequence('infra_config_type', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('infra_config_type', 'id'))), true) FROM infra_config_type;
