-- 由 mysql/ai/03_system_menu_data_ai.sql 生成；请修改 MySQL 源文件后重新生成。

-- 停写后按固定 ID 补充缺失记录，不覆盖已保存的配置。

SET standard_conforming_strings = on;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900001, 'AI 助手', '', 110000000, 0, '/ai', 'ep:chat-dot-round', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'group', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900001);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900101, '供应商与模型', '', 110010000, 10000000900001, 'catalog', 'ep:connection', 'ai/catalog/index', 'AiCatalog', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900101);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900102, '查询供应商', 'ai:provider:query', 110010001, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900102);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900103, '新增供应商', 'ai:provider:create', 110010002, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900103);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900104, '编辑或启停供应商', 'ai:provider:update', 110010003, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900104);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900105, '更换供应商地址与密钥', 'ai:provider:rotate', 110010004, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900105);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900106, '查询模型', 'ai:model:query', 110010005, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900106);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900107, '新增模型', 'ai:model:create', 110010006, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900107);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900108, '编辑或启停模型', 'ai:model:update', 110010007, 10000000900101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900108);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900201, '接口权限', '', 110020000, 10000000900001, 'tool', 'ep:lock', 'ai/tool/index', 'AiTool', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900201);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900202, '查询接口', 'ai:tool:query', 110020001, 10000000900201, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900202);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900203, '设置接口', 'ai:tool:update', 110020002, 10000000900201, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900203);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900301, '我的对话', '', 110030000, 10000000900001, 'chat', 'ep:chat-line-round', 'ai/chat/index', 'AiChat', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900301);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900302, '查看本人对话', 'ai:chat:query', 110030001, 10000000900301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900302);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900303, '发送或拒绝', 'ai:chat:send', 110030002, 10000000900301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900303);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900304, '批准写操作', 'ai:chat:confirm', 110030003, 10000000900301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900304);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900305, '删除本人对话', 'ai:chat:delete', 110030004, 10000000900301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900305);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900401, '调用用量', '', 110040000, 10000000900001, 'usage', 'ep:data-analysis', 'ai/usage/index', 'AiUsage', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900401);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url)
SELECT 10000000900402, '查询用量', 'ai:usage:query', 110040001, 10000000900401, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', TRUE, NULL
WHERE NOT EXISTS (SELECT 1 FROM system_menu WHERE id = 10000000900402);

SELECT setval(pg_get_serial_sequence('system_menu', 'id'), GREATEST(MAX(id), nextval(pg_get_serial_sequence('system_menu', 'id'))), true) FROM system_menu;
