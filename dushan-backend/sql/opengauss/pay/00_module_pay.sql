-- module_pay 建表脚本
-- 数据库方言：opengauss
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- pay_app：支付应用
CREATE TABLE pay_app (
	app_code VARCHAR(32) NOT NULL, 
	name VARCHAR(64) NOT NULL, 
	status INTEGER NOT NULL, 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_pay_app_app_code UNIQUE (app_code)
);
CREATE INDEX ix_pay_app_status ON pay_app (status, id);
COMMENT ON TABLE pay_app IS '支付应用';
COMMENT ON COLUMN pay_app.app_code IS '应用代码';
COMMENT ON COLUMN pay_app.name IS '名称';
COMMENT ON COLUMN pay_app.status IS '启用状态';
COMMENT ON COLUMN pay_app.version IS '版本';
COMMENT ON COLUMN pay_app.id IS '主键 ID';
COMMENT ON COLUMN pay_app.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_app.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_app.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_app.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_app.deleted IS '是否已删除';


-- pay_channel：渠道绑定
CREATE TABLE pay_channel (
	app_id BIGINT NOT NULL, 
	product VARCHAR(16) NOT NULL, 
	merchant_no VARCHAR(64) NOT NULL, 
	gateway_app_id VARCHAR(64) NOT NULL, 
	credential_ref VARCHAR(64) NOT NULL, 
	status INTEGER NOT NULL, 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_channel_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT uq_pay_channel_product UNIQUE (app_id, product)
);
CREATE INDEX ix_pay_channel_app_id ON pay_channel (app_id, status, id);
COMMENT ON TABLE pay_channel IS '渠道绑定';
COMMENT ON COLUMN pay_channel.app_id IS '应用ID';
COMMENT ON COLUMN pay_channel.product IS '渠道产品';
COMMENT ON COLUMN pay_channel.merchant_no IS '商户号';
COMMENT ON COLUMN pay_channel.gateway_app_id IS '渠道应用号';
COMMENT ON COLUMN pay_channel.credential_ref IS '凭据引用';
COMMENT ON COLUMN pay_channel.status IS '启用状态';
COMMENT ON COLUMN pay_channel.version IS '版本';
COMMENT ON COLUMN pay_channel.id IS '主键 ID';
COMMENT ON COLUMN pay_channel.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_channel.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_channel.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_channel.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_channel.deleted IS '是否已删除';


-- pay_order：支付主单
CREATE TABLE pay_order (
	app_id BIGINT NOT NULL, 
	biz_no VARCHAR(64) NOT NULL, 
	member_id BIGINT NOT NULL, 
	subject VARCHAR(127) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	attempt_count INTEGER NOT NULL, 
	paid_seq INTEGER, 
	paid_at TIMESTAMP WITHOUT TIME ZONE, 
	closed_at TIMESTAMP WITHOUT TIME ZONE, 
	review_code VARCHAR(32), 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_order_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT uq_pay_order_biz_no UNIQUE (app_id, biz_no)
);
CREATE INDEX ix_pay_order_app_id ON pay_order (app_id, state, id);
CREATE INDEX ix_pay_order_expires_at ON pay_order (state, expires_at, id);
CREATE INDEX ix_pay_order_member_id ON pay_order (member_id, state, create_time, id);
COMMENT ON TABLE pay_order IS '支付主单';
COMMENT ON COLUMN pay_order.app_id IS '应用ID';
COMMENT ON COLUMN pay_order.biz_no IS '业务单号';
COMMENT ON COLUMN pay_order.member_id IS '会员ID';
COMMENT ON COLUMN pay_order.subject IS '订单标题';
COMMENT ON COLUMN pay_order.amount_fen IS '金额（分）';
COMMENT ON COLUMN pay_order.currency IS '币种';
COMMENT ON COLUMN pay_order.state IS '状态';
COMMENT ON COLUMN pay_order.expires_at IS '截止时间';
COMMENT ON COLUMN pay_order.attempt_count IS '尝试次数';
COMMENT ON COLUMN pay_order.paid_seq IS '首次成功序号';
COMMENT ON COLUMN pay_order.paid_at IS '收款时间';
COMMENT ON COLUMN pay_order.closed_at IS '关闭时间';
COMMENT ON COLUMN pay_order.review_code IS '复核码';
COMMENT ON COLUMN pay_order.version IS '版本';
COMMENT ON COLUMN pay_order.id IS '主键 ID';
COMMENT ON COLUMN pay_order.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_order.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_order.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_order.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_order.deleted IS '是否已删除';


-- pay_attempt：支付尝试
CREATE TABLE pay_attempt (
	order_id BIGINT NOT NULL, 
	seq_no INTEGER NOT NULL, 
	channel_id BIGINT NOT NULL, 
	request_key VARCHAR(64) NOT NULL, 
	out_trade_no VARCHAR(32) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	next_check_at TIMESTAMP WITHOUT TIME ZONE, 
	check_count INTEGER NOT NULL, 
	lease_token VARCHAR(32), 
	lease_until TIMESTAMP WITHOUT TIME ZONE, 
	last_code VARCHAR(32), 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_attempt_order FOREIGN KEY(order_id) REFERENCES pay_order (id), 
	CONSTRAINT fk_pay_attempt_channel FOREIGN KEY(channel_id) REFERENCES pay_channel (id), 
	CONSTRAINT uq_pay_attempt_seq_no UNIQUE (order_id, seq_no), 
	CONSTRAINT uq_pay_attempt_request_key UNIQUE (order_id, request_key), 
	CONSTRAINT uq_pay_attempt_out_trade_no UNIQUE (out_trade_no)
);
CREATE INDEX ix_pay_attempt_channel_id ON pay_attempt (channel_id, id);
CREATE INDEX ix_pay_attempt_next_check_at ON pay_attempt (state, next_check_at, id);
COMMENT ON TABLE pay_attempt IS '支付尝试';
COMMENT ON COLUMN pay_attempt.order_id IS '主单ID';
COMMENT ON COLUMN pay_attempt.seq_no IS '尝试序号';
COMMENT ON COLUMN pay_attempt.channel_id IS '渠道ID';
COMMENT ON COLUMN pay_attempt.request_key IS '请求键';
COMMENT ON COLUMN pay_attempt.out_trade_no IS '商户外单号';
COMMENT ON COLUMN pay_attempt.state IS '状态';
COMMENT ON COLUMN pay_attempt.expires_at IS '截止时间';
COMMENT ON COLUMN pay_attempt.next_check_at IS '下次查询时间';
COMMENT ON COLUMN pay_attempt.check_count IS '查询次数';
COMMENT ON COLUMN pay_attempt.lease_token IS '租约令牌';
COMMENT ON COLUMN pay_attempt.lease_until IS '租约到期时间';
COMMENT ON COLUMN pay_attempt.last_code IS '处理码';
COMMENT ON COLUMN pay_attempt.version IS '版本';
COMMENT ON COLUMN pay_attempt.id IS '主键 ID';
COMMENT ON COLUMN pay_attempt.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_attempt.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_attempt.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_attempt.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_attempt.deleted IS '是否已删除';


-- pay_demo_order：示例订单
CREATE TABLE pay_demo_order (
	member_id BIGINT NOT NULL, 
	title VARCHAR(127) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	pay_order_id BIGINT NOT NULL, 
	paid BOOLEAN NOT NULL, 
	refunded BOOLEAN NOT NULL, 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_demo_order_pay_order FOREIGN KEY(pay_order_id) REFERENCES pay_order (id), 
	CONSTRAINT uq_pay_demo_order_pay_order_id UNIQUE (pay_order_id)
);
CREATE INDEX ix_pay_demo_order_member_id ON pay_demo_order (member_id, create_time, id);
COMMENT ON TABLE pay_demo_order IS '示例订单';
COMMENT ON COLUMN pay_demo_order.member_id IS '会员ID';
COMMENT ON COLUMN pay_demo_order.title IS '标题';
COMMENT ON COLUMN pay_demo_order.amount_fen IS '金额（分）';
COMMENT ON COLUMN pay_demo_order.pay_order_id IS '支付主单ID';
COMMENT ON COLUMN pay_demo_order.paid IS '已付';
COMMENT ON COLUMN pay_demo_order.refunded IS '已退';
COMMENT ON COLUMN pay_demo_order.version IS '版本';
COMMENT ON COLUMN pay_demo_order.id IS '主键 ID';
COMMENT ON COLUMN pay_demo_order.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_demo_order.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_demo_order.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_demo_order.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_demo_order.deleted IS '是否已删除';


-- pay_receipt：收款流水
CREATE TABLE pay_receipt (
	attempt_id BIGINT NOT NULL, 
	provider VARCHAR(12) NOT NULL, 
	merchant_no VARCHAR(64) NOT NULL, 
	trade_no VARCHAR(64) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	paid_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	disposition VARCHAR(12) NOT NULL, 
	reason_code VARCHAR(32), 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_receipt_attempt FOREIGN KEY(attempt_id) REFERENCES pay_attempt (id), 
	CONSTRAINT uq_pay_receipt_provider UNIQUE (provider, merchant_no, trade_no)
);
CREATE INDEX ix_pay_receipt_attempt_id ON pay_receipt (attempt_id, id);
CREATE INDEX ix_pay_receipt_disposition ON pay_receipt (disposition, id);
COMMENT ON TABLE pay_receipt IS '收款流水';
COMMENT ON COLUMN pay_receipt.attempt_id IS '尝试ID';
COMMENT ON COLUMN pay_receipt.provider IS '支付机构';
COMMENT ON COLUMN pay_receipt.merchant_no IS '商户号';
COMMENT ON COLUMN pay_receipt.trade_no IS '渠道交易号';
COMMENT ON COLUMN pay_receipt.amount_fen IS '金额（分）';
COMMENT ON COLUMN pay_receipt.currency IS '币种';
COMMENT ON COLUMN pay_receipt.paid_at IS '收款时间';
COMMENT ON COLUMN pay_receipt.disposition IS '入账处置';
COMMENT ON COLUMN pay_receipt.reason_code IS '原因码';
COMMENT ON COLUMN pay_receipt.id IS '主键 ID';
COMMENT ON COLUMN pay_receipt.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_receipt.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_receipt.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_receipt.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_receipt.deleted IS '是否已删除';


-- pay_refund：全额原路退款
CREATE TABLE pay_refund (
	app_id BIGINT NOT NULL, 
	receipt_id BIGINT NOT NULL, 
	biz_refund_no VARCHAR(64) NOT NULL, 
	out_refund_no VARCHAR(32) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	reason_code VARCHAR(32) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	channel_refund_no VARCHAR(64), 
	refunded_at TIMESTAMP WITHOUT TIME ZONE, 
	next_check_at TIMESTAMP WITHOUT TIME ZONE, 
	check_count INTEGER NOT NULL, 
	lease_token VARCHAR(32), 
	lease_until TIMESTAMP WITHOUT TIME ZONE, 
	last_code VARCHAR(32), 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_refund_app FOREIGN KEY(app_id) REFERENCES pay_app (id), 
	CONSTRAINT fk_pay_refund_receipt FOREIGN KEY(receipt_id) REFERENCES pay_receipt (id), 
	CONSTRAINT uq_pay_refund_biz_refund_no UNIQUE (app_id, biz_refund_no), 
	CONSTRAINT uq_pay_refund_out_refund_no UNIQUE (out_refund_no), 
	CONSTRAINT uq_pay_refund_receipt_id UNIQUE (receipt_id)
);
CREATE INDEX ix_pay_refund_next_check_at ON pay_refund (state, next_check_at, id);
COMMENT ON TABLE pay_refund IS '全额原路退款';
COMMENT ON COLUMN pay_refund.app_id IS '应用ID';
COMMENT ON COLUMN pay_refund.receipt_id IS '流水ID';
COMMENT ON COLUMN pay_refund.biz_refund_no IS '业务退款号';
COMMENT ON COLUMN pay_refund.out_refund_no IS '商户退款号';
COMMENT ON COLUMN pay_refund.amount_fen IS '金额（分）';
COMMENT ON COLUMN pay_refund.reason_code IS '原因码';
COMMENT ON COLUMN pay_refund.state IS '状态';
COMMENT ON COLUMN pay_refund.channel_refund_no IS '渠道退款号';
COMMENT ON COLUMN pay_refund.refunded_at IS '退款时间';
COMMENT ON COLUMN pay_refund.next_check_at IS '下次查询时间';
COMMENT ON COLUMN pay_refund.check_count IS '查询次数';
COMMENT ON COLUMN pay_refund.lease_token IS '租约令牌';
COMMENT ON COLUMN pay_refund.lease_until IS '租约到期时间';
COMMENT ON COLUMN pay_refund.last_code IS '处理码';
COMMENT ON COLUMN pay_refund.version IS '版本';
COMMENT ON COLUMN pay_refund.id IS '主键 ID';
COMMENT ON COLUMN pay_refund.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_refund.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_refund.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_refund.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_refund.deleted IS '是否已删除';


-- pay_notice：业务通知
CREATE TABLE pay_notice (
	event_no VARCHAR(32) NOT NULL, 
	order_id BIGINT NOT NULL, 
	refund_id BIGINT, 
	event_type VARCHAR(16) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	attempts INTEGER NOT NULL, 
	next_at TIMESTAMP WITHOUT TIME ZONE, 
	lease_token VARCHAR(32), 
	lease_until TIMESTAMP WITHOUT TIME ZONE, 
	last_code VARCHAR(32), 
	done_at TIMESTAMP WITHOUT TIME ZONE, 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_notice_order FOREIGN KEY(order_id) REFERENCES pay_order (id), 
	CONSTRAINT fk_pay_notice_refund FOREIGN KEY(refund_id) REFERENCES pay_refund (id), 
	CONSTRAINT uq_pay_notice_event_no UNIQUE (event_no), 
	CONSTRAINT uq_pay_notice_event_type UNIQUE (order_id, event_type)
);
CREATE INDEX ix_pay_notice_next_at ON pay_notice (state, next_at, id);
COMMENT ON TABLE pay_notice IS '业务通知';
COMMENT ON COLUMN pay_notice.event_no IS '事件号';
COMMENT ON COLUMN pay_notice.order_id IS '主单ID';
COMMENT ON COLUMN pay_notice.refund_id IS '退款ID';
COMMENT ON COLUMN pay_notice.event_type IS '事件类型';
COMMENT ON COLUMN pay_notice.state IS '状态';
COMMENT ON COLUMN pay_notice.attempts IS '执行次数';
COMMENT ON COLUMN pay_notice.next_at IS '下次执行时间';
COMMENT ON COLUMN pay_notice.lease_token IS '租约令牌';
COMMENT ON COLUMN pay_notice.lease_until IS '租约到期时间';
COMMENT ON COLUMN pay_notice.last_code IS '处理码';
COMMENT ON COLUMN pay_notice.done_at IS '完成时间';
COMMENT ON COLUMN pay_notice.version IS '版本';
COMMENT ON COLUMN pay_notice.id IS '主键 ID';
COMMENT ON COLUMN pay_notice.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_notice.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_notice.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_notice.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_notice.deleted IS '是否已删除';


-- pay_notice_log：通知执行日志
CREATE TABLE pay_notice_log (
	notice_id BIGINT NOT NULL, 
	attempt_no INTEGER NOT NULL, 
	started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITHOUT TIME ZONE, 
	outcome VARCHAR(16), 
	result_code VARCHAR(32), 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_pay_notice_log_notice FOREIGN KEY(notice_id) REFERENCES pay_notice (id), 
	CONSTRAINT uq_pay_notice_log_notice_id UNIQUE (notice_id, attempt_no)
);
CREATE INDEX ix_pay_notice_log_started_at ON pay_notice_log (started_at, id);
COMMENT ON TABLE pay_notice_log IS '通知执行日志';
COMMENT ON COLUMN pay_notice_log.notice_id IS '通知ID';
COMMENT ON COLUMN pay_notice_log.attempt_no IS '执行序号';
COMMENT ON COLUMN pay_notice_log.started_at IS '开始时间';
COMMENT ON COLUMN pay_notice_log.finished_at IS '结束时间';
COMMENT ON COLUMN pay_notice_log.outcome IS '事务结论';
COMMENT ON COLUMN pay_notice_log.result_code IS '处理结果码';
COMMENT ON COLUMN pay_notice_log.id IS '主键 ID';
COMMENT ON COLUMN pay_notice_log.creator IS '创建者账号 ID';
COMMENT ON COLUMN pay_notice_log.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN pay_notice_log.updater IS '更新者账号 ID';
COMMENT ON COLUMN pay_notice_log.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN pay_notice_log.deleted IS '是否已删除';
