-- 由 mysql/crm/03_system_menu_data_crm.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300001, '客户管理', '', 104000000, 0, '/crm', 'ep:briefcase', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300101, '客户跟进', '', 104010000, 10000000300001, 'customer', 'ep:user', 'crm/customer/index', 'CrmCustomer', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300102, '档案查询', 'crm:customer:query', 104010001, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300103, '新建线索', 'crm:customer:create', 104010002, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300104, '编辑档案', 'crm:customer:update', 104010003, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300105, '转客户', 'crm:customer:convert', 104010004, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300106, '新增联系人', 'crm:contact:create', 104010005, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300107, '编辑联系人', 'crm:contact:update', 104010006, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300108, '新增跟进', 'crm:follow-up:create', 104010007, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300109, '应收查询', 'crm:receivable:query', 104010008, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300110, '登记应收', 'crm:receivable:create', 104010009, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300111, '标记已收', 'crm:receivable:settle', 104010010, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000300112, '作废应收', 'crm:receivable:void', 104010011, 10000000300101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700001, '审批', '', 108000000, 0, '/bpm', 'ep:checked', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700101, '我的待办', '', 108010000, 10000000700001, 'todo', 'ep:list', 'bpm/todo/index', 'BpmTodo', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700102, '查询待办', 'bpm:task:todo', 108010001, 10000000700101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700103, '办理审批', 'bpm:task:handle', 108010002, 10000000700101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700201, '我已办', '', 108020000, 10000000700001, 'done', 'ep:finished', 'bpm/done/index', 'BpmDone', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700202, '查询已办', 'bpm:task:done', 108020001, 10000000700201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700301, '我发起的', '', 108030000, 10000000700001, 'mine', 'ep:document', 'bpm/mine/index', 'BpmMine', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700302, '查询本人申请', 'bpm:instance:query', 108030001, 10000000700301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700303, '撤回申请', 'bpm:instance:withdraw', 108030002, 10000000700301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700401, '抄送我的', '', 108040000, 10000000700001, 'cc', 'ep:message', 'bpm/cc/index', 'BpmCc', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700402, '查询抄送', 'bpm:cc:query', 108040001, 10000000700401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700501, '审批设置', '', 108050000, 10000000700001, 'rule', 'ep:setting', 'bpm/rule/index', 'BpmRule', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700502, '查询规则', 'bpm:rule:query', 108050001, 10000000700501, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700503, '保存规则', 'bpm:rule:update', 108050002, 10000000700501, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000700504, '终止失效申请', 'bpm:instance:terminate', 108050003, 10000000700501, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;
