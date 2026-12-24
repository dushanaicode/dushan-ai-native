SET NAMES utf8mb4;

SET time_zone = '+00:00';

INSERT IGNORE INTO `system_menu` (`id`, `name`, `permission`, `sort`, `parent_id`, `path`, `icon`, `component`, `component_name`, `status`, `visible`, `keep_alive`, `always_show`, `creator`, `create_time`, `updater`, `update_time`, `deleted`, `kind`, `data_permission`, `url`) VALUES
(10000000900001, 'AI 助手', '', 110000000, 0, '/ai', 'ep:chat-dot-round', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'group', 0, NULL),
(10000000900101, '供应商与模型', '', 110010000, 10000000900001, 'catalog', 'ep:connection', 'ai/catalog/index', 'AiCatalog', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'page', 0, NULL),
(10000000900102, '查询供应商', 'ai:provider:query', 110010001, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900103, '新增供应商', 'ai:provider:create', 110010002, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900104, '编辑或启停供应商', 'ai:provider:update', 110010003, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900105, '更换供应商地址与密钥', 'ai:provider:rotate', 110010004, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900106, '查询模型', 'ai:model:query', 110010005, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900107, '新增模型', 'ai:model:create', 110010006, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900108, '编辑或启停模型', 'ai:model:update', 110010007, 10000000900101, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900201, '接口权限', '', 110020000, 10000000900001, 'tool', 'ep:lock', 'ai/tool/index', 'AiTool', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'page', 0, NULL),
(10000000900202, '查询接口', 'ai:tool:query', 110020001, 10000000900201, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900203, '设置接口', 'ai:tool:update', 110020002, 10000000900201, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900301, '我的对话', '', 110030000, 10000000900001, 'chat', 'ep:chat-line-round', 'ai/chat/index', 'AiChat', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'page', 0, NULL),
(10000000900302, '查看本人对话', 'ai:chat:query', 110030001, 10000000900301, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900303, '发送或拒绝', 'ai:chat:send', 110030002, 10000000900301, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900304, '批准写操作', 'ai:chat:confirm', 110030003, 10000000900301, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900305, '删除本人对话', 'ai:chat:delete', 110030004, 10000000900301, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 0, NULL),
(10000000900401, '调用用量', '', 110040000, 10000000900001, 'usage', 'ep:data-analysis', 'ai/usage/index', 'AiUsage', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'page', 0, NULL),
(10000000900402, '查询用量', 'ai:usage:query', 110040001, 10000000900401, '', '', '', '', 1, 1, 0, 0, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0, 'action', 1, NULL);
