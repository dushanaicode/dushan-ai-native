-- 商城交易时限。安装只写初值，重复导入不得覆盖管理员已修改的参数。
SET NAMES utf8mb4;
SET time_zone = '+00:00';

INSERT IGNORE INTO `infra_config_type` (`id`, `module`, `name`, `code`, `status`, `remark`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10800000010001, 'system', '商城交易时限', 'TRADE_DEADLINES', 1, '按当前配置判断未结束的交易', 'admin', UTC_TIMESTAMP(), 'admin', UTC_TIMESTAMP(), 0);

INSERT IGNORE INTO `infra_config_data` (`id`, `type_id`, `name`, `key`, `value`, `description`, `input_type`, `input_props`, `sort`, `visible`, `remark`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10800000030001, 10800000010001, '自动确认收货天数', 'trade.auto_receive_days', '14', '实物发货至自动确认收货的天数，限 1–90 的整数', 'number', '{"min":1,"max":90,"step":1,"precision":0}', 10, 1, NULL, 'admin', UTC_TIMESTAMP(), 'admin', UTC_TIMESTAMP(), 0),
(10800000030002, 10800000010001, '自助退款天数', 'trade.self_refund_days', '7', '订单完成后允许自助申请退款的天数，限 1–90 的整数', 'number', '{"min":1,"max":90,"step":1,"precision":0}', 20, 1, NULL, 'admin', UTC_TIMESTAMP(), 'admin', UTC_TIMESTAMP(), 0);

-- 仅安装应用和任务，不配置渠道、启用支付或给角色授权。
INSERT IGNORE INTO `pay_app` (`id`, `app_code`, `name`, `status`, `version`, `creator`, `create_time`, `updater`, `update_time`, `deleted`) VALUES
(10800000020001, 'TRADE', '商城交易 / Trade', 0, 1, 'system', NOW(), 'system', NOW(), b'0');

INSERT IGNORE INTO `infra_job` (`id`, `name`, `status`, `handler_name`, `handler_param`, `cron_expression`, `retry_count`, `retry_interval`, `monitor_timeout`, `creator`, `create_time`, `updater`, `update_time`, `deleted`, `parameters`, `revision`, `effective_at`, `max_instances`, `timeout_seconds`, `retry_backoff`, `stop_after_failure`) VALUES
(10800000050001, '核对交易关单 / Reconcile closed orders', 1, 'trade.order.reconcile', '{}', '* * * * *', 0, 0, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0),
(10800000050002, '自动确认收货 / Confirm delivery', 1, 'trade.order.receive', '{}', '0 * * * *', 0, 0, 60000, 'system', NOW(), 'system', NOW(), b'0', '{}', 'seed-1', UTC_TIMESTAMP(), 1, 300, 1, 0);

-- 模拟付款按钮 10000000500305 由支付模块安装。
INSERT IGNORE INTO `system_menu` (`id`, `name`, `permission`, `sort`, `parent_id`, `path`, `icon`, `component`, `component_name`, `status`, `visible`, `keep_alive`, `always_show`, `creator`, `create_time`, `updater`, `update_time`, `deleted`, `kind`, `data_permission`, `url`) VALUES
(10000000800001, '商城交易', '', 109000000, 0, '/trade', 'ep:shopping-cart', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'group', 0, NULL),
(10000000800101, '订单', '', 109010000, 10000000800001, 'order', 'ep:tickets', 'trade/order/index', 'TradeOrder', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'page', 0, NULL),
(10000000800102, '查询', 'trade:order:query', 109010001, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800103, '领取', 'trade:order:claim', 109010002, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800104, '解除领取', 'trade:order:release', 109010003, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800105, '发货', 'trade:order:ship', 109010004, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800106, '登记开通', 'trade:order:complete', 109010005, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800107, '取消', 'trade:order:cancel', 109010006, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800108, '订单交接', 'trade:order:handover', 109010007, 10000000800101, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800201, '退款审核', '', 109020000, 10000000800001, 'refund', 'ep:refresh-left', 'trade/refund/index', 'TradeRefund', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'page', 0, NULL),
(10000000800202, '查询', 'trade:refund:query', 109020001, 10000000800201, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL),
(10000000800203, '审核', 'trade:refund:review', 109020002, 10000000800201, '', '', '', '', 1, 1, 0, 0, 'system', NOW(), 'system', NOW(), 0, 'action', 0, NULL);
