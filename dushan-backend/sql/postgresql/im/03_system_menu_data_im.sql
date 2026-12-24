-- 由 mysql/im/03_system_menu_data_im.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET standard_conforming_strings = on;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400001, '协作', '', 105000000, 0, '/im', 'ep:chat-dot-round', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'group', FALSE, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400101, '消息', '', 105010000, 10000000400001, 'chat', 'ep:chat-line-square', 'im/chat/index', 'ImChat', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL),
(10000000400201, '客服工作台', '', 105020000, 10000000400001, 'service', 'ep:service', 'im/service/index', 'ImService', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL),
(10000000400301, 'IM 配置', '', 105030000, 10000000400001, 'config', 'ep:setting', 'im/config/index', 'ImConfig', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'page', FALSE, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400102, '使用消息', 'im:chat:use', 105010001, 10000000400101, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL),
(10000000400202, '接待会员', 'im:service:serve', 105020001, 10000000400201, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL),
(10000000400302, '查看 IM 配置', 'im:config:query', 105030001, 10000000400301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL),
(10000000400303, '保存 IM 配置', 'im:config:save', 105030002, 10000000400301, '', '', '', '', 1, TRUE, FALSE, FALSE, 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), 'system', (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), FALSE, 'action', FALSE, NULL);

SELECT setval(pg_get_serial_sequence('system_menu', 'id'), MAX(id), true) FROM system_menu;
