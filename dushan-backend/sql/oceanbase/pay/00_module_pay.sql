-- module_pay 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- pay_app：支付应用
CREATE TABLE pay_app (
	app_code VARCHAR(32) NOT NULL COMMENT '应用代码', 
	name VARCHAR(64) NOT NULL COMMENT '名称', 
	status INTEGER NOT NULL COMMENT '启用状态', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_pay_app_app_code UNIQUE (app_code)
)COMMENT='支付应用' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_app_status ON pay_app (status, id);


-- pay_channel：渠道绑定
CREATE TABLE pay_channel (
	app_id BIGINT NOT NULL COMMENT '应用ID', 
	product VARCHAR(16) NOT NULL COMMENT '渠道产品', 
	merchant_no VARCHAR(64) NOT NULL COMMENT '商户号', 
	gateway_app_id VARCHAR(64) NOT NULL COMMENT '渠道应用号', 
	credential_ref VARCHAR(64) NOT NULL COMMENT '凭据引用', 
	status INTEGER NOT NULL COMMENT '启用状态', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_channel_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT uq_pay_channel_product UNIQUE (app_id, product)
)COMMENT='渠道绑定' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_channel_app_id ON pay_channel (app_id, status, id);


-- pay_order：支付主单
CREATE TABLE pay_order (
	app_id BIGINT NOT NULL COMMENT '应用ID', 
	biz_no VARCHAR(64) NOT NULL COMMENT '业务单号', 
	member_id BIGINT NOT NULL COMMENT '会员ID', 
	subject VARCHAR(127) NOT NULL COMMENT '订单标题', 
	amount_fen BIGINT NOT NULL COMMENT '金额（分）', 
	currency VARCHAR(3) NOT NULL COMMENT '币种', 
	state VARCHAR(16) NOT NULL COMMENT '状态', 
	expires_at DATETIME NOT NULL COMMENT '截止时间', 
	attempt_count INTEGER NOT NULL COMMENT '尝试次数', 
	paid_seq INTEGER COMMENT '首次成功序号', 
	paid_at DATETIME COMMENT '收款时间', 
	closed_at DATETIME COMMENT '关闭时间', 
	review_code VARCHAR(32) COMMENT '复核码', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_order_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT uq_pay_order_biz_no UNIQUE (app_id, biz_no)
)COMMENT='支付主单' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_order_app_id ON pay_order (app_id, state, id);
CREATE INDEX ix_pay_order_expires_at ON pay_order (state, expires_at, id);
CREATE INDEX ix_pay_order_member_id ON pay_order (member_id, state, create_time, id);


-- pay_attempt：支付尝试
CREATE TABLE pay_attempt (
	order_id BIGINT NOT NULL COMMENT '主单ID', 
	seq_no INTEGER NOT NULL COMMENT '尝试序号', 
	channel_id BIGINT NOT NULL COMMENT '渠道ID', 
	request_key VARCHAR(64) NOT NULL COMMENT '请求键', 
	out_trade_no VARCHAR(32) NOT NULL COMMENT '商户外单号', 
	state VARCHAR(16) NOT NULL COMMENT '状态', 
	expires_at DATETIME NOT NULL COMMENT '截止时间', 
	next_check_at DATETIME COMMENT '下次查询时间', 
	check_count INTEGER NOT NULL COMMENT '查询次数', 
	lease_token VARCHAR(32) COMMENT '租约令牌', 
	lease_until DATETIME COMMENT '租约到期时间', 
	last_code VARCHAR(32) COMMENT '处理码', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_attempt_order FOREIGN KEY(order_id) REFERENCES pay_order (id), 
	CONSTRAINT fk_pay_attempt_channel FOREIGN KEY(channel_id) REFERENCES pay_channel (id), 
	CONSTRAINT uq_pay_attempt_seq_no UNIQUE (order_id, seq_no), 
	CONSTRAINT uq_pay_attempt_request_key UNIQUE (order_id, request_key), 
	CONSTRAINT uq_pay_attempt_out_trade_no UNIQUE (out_trade_no)
)COMMENT='支付尝试' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_attempt_channel_id ON pay_attempt (channel_id, id);
CREATE INDEX ix_pay_attempt_next_check_at ON pay_attempt (state, next_check_at, id);


-- pay_demo_order：示例订单
CREATE TABLE pay_demo_order (
	member_id BIGINT NOT NULL COMMENT '会员ID', 
	title VARCHAR(127) NOT NULL COMMENT '标题', 
	amount_fen BIGINT NOT NULL COMMENT '金额（分）', 
	pay_order_id BIGINT NOT NULL COMMENT '支付主单ID', 
	paid BOOL NOT NULL COMMENT '已付', 
	refunded BOOL NOT NULL COMMENT '已退', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_demo_order_pay_order FOREIGN KEY(pay_order_id) REFERENCES pay_order (id), 
	CONSTRAINT uq_pay_demo_order_pay_order_id UNIQUE (pay_order_id)
)COMMENT='示例订单' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_demo_order_member_id ON pay_demo_order (member_id, create_time, id);


-- pay_receipt：收款流水
CREATE TABLE pay_receipt (
	attempt_id BIGINT NOT NULL COMMENT '尝试ID', 
	provider VARCHAR(12) NOT NULL COMMENT '支付机构', 
	merchant_no VARCHAR(64) NOT NULL COMMENT '商户号', 
	trade_no VARCHAR(64) NOT NULL COMMENT '渠道交易号', 
	amount_fen BIGINT NOT NULL COMMENT '金额（分）', 
	currency VARCHAR(3) NOT NULL COMMENT '币种', 
	paid_at DATETIME NOT NULL COMMENT '收款时间', 
	disposition VARCHAR(12) NOT NULL COMMENT '入账处置', 
	reason_code VARCHAR(32) COMMENT '原因码', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_receipt_attempt FOREIGN KEY(attempt_id) REFERENCES pay_attempt (id), 
	CONSTRAINT uq_pay_receipt_provider UNIQUE (provider, merchant_no, trade_no)
)COMMENT='收款流水' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_receipt_attempt_id ON pay_receipt (attempt_id, id);
CREATE INDEX ix_pay_receipt_disposition ON pay_receipt (disposition, id);


-- pay_refund：全额原路退款
CREATE TABLE pay_refund (
	app_id BIGINT NOT NULL COMMENT '应用ID', 
	receipt_id BIGINT NOT NULL COMMENT '流水ID', 
	biz_refund_no VARCHAR(64) NOT NULL COMMENT '业务退款号', 
	out_refund_no VARCHAR(32) NOT NULL COMMENT '商户退款号', 
	amount_fen BIGINT NOT NULL COMMENT '金额（分）', 
	reason_code VARCHAR(32) NOT NULL COMMENT '原因码', 
	state VARCHAR(16) NOT NULL COMMENT '状态', 
	channel_refund_no VARCHAR(64) COMMENT '渠道退款号', 
	refunded_at DATETIME COMMENT '退款时间', 
	next_check_at DATETIME COMMENT '下次查询时间', 
	check_count INTEGER NOT NULL COMMENT '查询次数', 
	lease_token VARCHAR(32) COMMENT '租约令牌', 
	lease_until DATETIME COMMENT '租约到期时间', 
	last_code VARCHAR(32) COMMENT '处理码', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_refund_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT fk_pay_refund_receipt FOREIGN KEY(receipt_id) REFERENCES pay_receipt (id), 
	CONSTRAINT uq_pay_refund_biz_refund_no UNIQUE (app_id, biz_refund_no), 
	CONSTRAINT uq_pay_refund_out_refund_no UNIQUE (out_refund_no), 
	CONSTRAINT uq_pay_refund_receipt_id UNIQUE (receipt_id)
)COMMENT='全额原路退款' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_refund_next_check_at ON pay_refund (state, next_check_at, id);


-- pay_notice：业务通知
CREATE TABLE pay_notice (
	event_no VARCHAR(32) NOT NULL COMMENT '事件号', 
	order_id BIGINT NOT NULL COMMENT '主单ID', 
	refund_id BIGINT COMMENT '退款ID', 
	event_type VARCHAR(16) NOT NULL COMMENT '事件类型', 
	state VARCHAR(16) NOT NULL COMMENT '状态', 
	attempts INTEGER NOT NULL COMMENT '执行次数', 
	next_at DATETIME COMMENT '下次执行时间', 
	lease_token VARCHAR(32) COMMENT '租约令牌', 
	lease_until DATETIME COMMENT '租约到期时间', 
	last_code VARCHAR(32) COMMENT '处理码', 
	done_at DATETIME COMMENT '完成时间', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_notice_order FOREIGN KEY(order_id) REFERENCES pay_order (id), 
	CONSTRAINT fk_pay_notice_refund FOREIGN KEY(refund_id) REFERENCES pay_refund (id), 
	CONSTRAINT uq_pay_notice_event_no UNIQUE (event_no), 
	CONSTRAINT uq_pay_notice_event_type UNIQUE (order_id, event_type)
)COMMENT='业务通知' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_notice_next_at ON pay_notice (state, next_at, id);


-- pay_notice_log：通知执行日志
CREATE TABLE pay_notice_log (
	notice_id BIGINT NOT NULL COMMENT '通知ID', 
	attempt_no INTEGER NOT NULL COMMENT '执行序号', 
	started_at DATETIME NOT NULL COMMENT '开始时间', 
	finished_at DATETIME COMMENT '结束时间', 
	outcome VARCHAR(16) COMMENT '事务结论', 
	result_code VARCHAR(32) COMMENT '处理结果码', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_notice_log_notice FOREIGN KEY(notice_id) REFERENCES pay_notice (id), 
	CONSTRAINT uq_pay_notice_log_notice_id UNIQUE (notice_id, attempt_no)
)COMMENT='通知执行日志' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pay_notice_log_started_at ON pay_notice_log (started_at, id);
