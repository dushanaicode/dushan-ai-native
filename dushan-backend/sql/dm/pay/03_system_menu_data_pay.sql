-- 由 mysql/pay/03_system_menu_data_pay.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500001, '支付', '', 106000000, 0, '/pay', 'ep:credit-card', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500101, '应用', '', 106010000, 10000000500001, 'app', 'ep:grid', 'pay/app/index', 'PayApp', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500102, '查询', 'pay:app:query', 106010001, 10000000500101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500103, '编辑', 'pay:app:update', 106010002, 10000000500101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500104, '启停', 'pay:app:update-status', 106010003, 10000000500101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500201, '渠道', '', 106020000, 10000000500001, 'channel', 'ep:connection', 'pay/channel/index', 'PayChannel', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500202, '查询', 'pay:channel:query', 106020001, 10000000500201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500203, '创建', 'pay:channel:create', 106020002, 10000000500201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500204, '编辑', 'pay:channel:update', 106020003, 10000000500201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500205, '启停', 'pay:channel:update-status', 106020004, 10000000500201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500301, '订单', '', 106030000, 10000000500001, 'order', 'ep:tickets', 'pay/order/index', 'PayOrder', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500302, '查询', 'pay:order:query', 106030001, 10000000500301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500303, '同步', 'pay:order:sync', 106030002, 10000000500301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500304, '关单', 'pay:order:close', 106030003, 10000000500301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500305, '模拟付款', 'pay:order:mock-pay', 106030004, 10000000500301, '', '', '', '', 0, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500401, '退款', '', 106040000, 10000000500001, 'refund', 'ep:refresh-left', 'pay/refund/index', 'PayRefund', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500402, '查询', 'pay:refund:query', 106040001, 10000000500401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500403, '创建', 'pay:refund:create', 106040002, 10000000500401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500404, '同步', 'pay:refund:sync', 106040003, 10000000500401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500405, '重试', 'pay:refund:retry', 106040004, 10000000500401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500501, '通知记录', '', 106050000, 10000000500001, 'notice', 'ep:bell', 'pay/notice/index', 'PayNotice', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500502, '查询', 'pay:notice:query', 106050001, 10000000500501, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500503, '重试', 'pay:notice:retry', 106050002, 10000000500501, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500601, '示例订单', '', 106060000, 10000000500001, 'demo-order', 'ep:document', 'pay/demo-order/index', 'PayDemoOrder', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500602, '查询', 'pay:demo-order:query', 106060001, 10000000500601, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500603, '创建', 'pay:demo-order:create', 106060002, 10000000500601, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000500604, '标记已支付', 'pay:demo-order:mock-pay', 106060003, 10000000500601, '', '', '', '', 0, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;
