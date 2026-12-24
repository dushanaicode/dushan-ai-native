-- 由 mysql/im/03_system_menu_data_im.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400001, '协作', '', 105000000, 0, '/im', 'ep:chat-dot-round', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400101, '消息', '', 105010000, 10000000400001, 'chat', 'ep:chat-line-square', 'im/chat/index', 'ImChat', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400201, '客服工作台', '', 105020000, 10000000400001, 'service', 'ep:service', 'im/service/index', 'ImService', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400301, 'IM 配置', '', 105030000, 10000000400001, 'config', 'ep:setting', 'im/config/index', 'ImConfig', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400102, '使用消息', 'im:chat:use', 105010001, 10000000400101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400202, '接待会员', 'im:service:serve', 105020001, 10000000400201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400302, '查看 IM 配置', 'im:config:query', 105030001, 10000000400301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000400303, '保存 IM 配置', 'im:config:save', 105030002, 10000000400301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;
