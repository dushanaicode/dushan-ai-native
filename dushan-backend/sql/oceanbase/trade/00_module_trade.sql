-- module_trade 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- trade_order：交易订单
CREATE TABLE trade_order (
	order_no VARCHAR(32) NOT NULL COMMENT '交易单号及购买请求键', 
	member_id BIGINT NOT NULL COMMENT '会员编号', 
	pay_order_id BIGINT NOT NULL COMMENT '支付主单编号', 
	spu_id BIGINT NOT NULL COMMENT '商品编号', 
	sku_id BIGINT NOT NULL COMMENT '规格组合编号', 
	spu_version INTEGER NOT NULL COMMENT '确认时商品版本', 
	product_name VARCHAR(128) NOT NULL COMMENT '成交商品名称', 
	spec_key VARCHAR(120) NOT NULL COMMENT '规格组合键', 
	spec_text VARCHAR(512) COMMENT '成交规格说明', 
	fulfillment_type VARCHAR(16) NOT NULL COMMENT '交付方式', 
	quantity INTEGER NOT NULL COMMENT '成交数量', 
	unit_price_fen BIGINT NOT NULL COMMENT '成交单价（分）', 
	amount_fen BIGINT NOT NULL COMMENT '订单总额（分）', 
	currency VARCHAR(3) NOT NULL COMMENT '币种', 
	state VARCHAR(16) NOT NULL COMMENT '订单状态', 
	version INTEGER NOT NULL COMMENT '订单版本', 
	expires_at DATETIME NOT NULL COMMENT '支付截止时间', 
	next_check_at DATETIME COMMENT '下一次核对时间', 
	paid_at DATETIME COMMENT '付款时间', 
	cancelled_at DATETIME COMMENT '取消时间', 
	delivery_target VARCHAR(128) COMMENT '开通对象', 
	receiver_name VARCHAR(32) COMMENT '收件人', 
	receiver_mobile VARCHAR(32) COMMENT '收件电话', 
	receiver_address VARCHAR(512) COMMENT '收件地址', 
	claimed_by BIGINT COMMENT '领取人编号', 
	claimed_at DATETIME COMMENT '领取时间', 
	carrier VARCHAR(64) COMMENT '承运方', 
	tracking_no VARCHAR(64) COMMENT '运单号', 
	shipped_at DATETIME COMMENT '发货时间', 
	auto_receive_at DATETIME COMMENT '自动确认期限', 
	delivery_ref VARCHAR(64) COMMENT '开通凭据号', 
	delivery_note VARCHAR(256) COMMENT '开通说明', 
	completed_at DATETIME COMMENT '完成时间', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_tr_o_no UNIQUE (order_no), 
	CONSTRAINT uq_tr_o_pay UNIQUE (pay_order_id), 
	CONSTRAINT ck_tr_o_ids CHECK (member_id > 0 AND pay_order_id > 0 AND spu_id > 0 AND sku_id > 0), 
	CONSTRAINT ck_tr_o_version CHECK (version > 0 AND spu_version > 0), 
	CONSTRAINT ck_tr_o_qty CHECK (quantity BETWEEN 1 AND 99), 
	CONSTRAINT ck_tr_o_amount CHECK (unit_price_fen BETWEEN 1 AND 9999999999 AND amount_fen BETWEEN 1 AND 9999999999 AND amount_fen = quantity * unit_price_fen AND currency = 'CNY'), 
	CONSTRAINT ck_tr_o_state CHECK (state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED','CANCELLED','REFUNDED')), 
	CONSTRAINT ck_tr_o_due CHECK (state NOT IN ('WAIT_PAY','SHIPPED') OR next_check_at IS NOT NULL), 
	CONSTRAINT ck_tr_o_delivery CHECK ((fulfillment_type = 'MANUAL' AND quantity = 1 AND state <> 'SHIPPED' AND delivery_target IS NOT NULL AND length(trim(delivery_target)) > 0 AND receiver_name IS NULL AND receiver_mobile IS NULL AND receiver_address IS NULL) OR (fulfillment_type = 'EXPRESS' AND delivery_target IS NULL AND receiver_name IS NOT NULL AND length(trim(receiver_name)) > 0 AND receiver_mobile IS NOT NULL AND length(trim(receiver_mobile)) > 0 AND receiver_address IS NOT NULL AND length(trim(receiver_address)) > 0)), 
	CONSTRAINT ck_tr_o_payment CHECK ((state = 'WAIT_PAY' AND paid_at IS NULL AND cancelled_at IS NULL) OR (state = 'CANCELLED' AND cancelled_at IS NOT NULL AND paid_at IS NULL) OR (state NOT IN ('WAIT_PAY','CANCELLED') AND paid_at IS NOT NULL AND cancelled_at IS NULL)), 
	CONSTRAINT ck_tr_o_claim CHECK ((claimed_by IS NULL AND claimed_at IS NULL AND state NOT IN ('FULFILLING','SHIPPED','COMPLETED')) OR (claimed_by IS NOT NULL AND claimed_by > 0 AND claimed_at IS NOT NULL AND (state IN ('FULFILLING','SHIPPED','COMPLETED') OR (state = 'REFUNDED' AND (shipped_at IS NOT NULL OR completed_at IS NOT NULL))))), 
	CONSTRAINT ck_tr_o_ship CHECK ((carrier IS NULL AND tracking_no IS NULL AND shipped_at IS NULL AND auto_receive_at IS NULL AND state <> 'SHIPPED' AND (state <> 'COMPLETED' OR fulfillment_type = 'MANUAL')) OR (fulfillment_type = 'EXPRESS' AND state IN ('SHIPPED','COMPLETED','REFUNDED') AND carrier IS NOT NULL AND length(trim(carrier)) > 0 AND tracking_no IS NOT NULL AND length(trim(tracking_no)) > 0 AND shipped_at IS NOT NULL AND auto_receive_at IS NOT NULL AND claimed_by IS NOT NULL)), 
	CONSTRAINT ck_tr_o_manual CHECK ((delivery_ref IS NULL AND delivery_note IS NULL AND (fulfillment_type = 'EXPRESS' OR completed_at IS NULL)) OR (fulfillment_type = 'MANUAL' AND delivery_ref IS NOT NULL AND length(trim(delivery_ref)) > 0 AND delivery_note IS NOT NULL AND length(trim(delivery_note)) > 0 AND completed_at IS NOT NULL AND claimed_by IS NOT NULL)), 
	CONSTRAINT ck_tr_o_complete CHECK ((completed_at IS NULL AND state <> 'COMPLETED') OR (completed_at IS NOT NULL AND state IN ('COMPLETED','REFUNDED') AND (fulfillment_type = 'MANUAL' OR shipped_at IS NOT NULL)))
)COMMENT='交易订单' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_tr_o_due ON trade_order (state, next_check_at, id);
CREATE INDEX ix_tr_o_member ON trade_order (member_id, create_time, id);
CREATE INDEX ix_tr_o_state ON trade_order (state, create_time, id);


-- trade_order_log：交易订单时间线
CREATE TABLE trade_order_log (
	order_id BIGINT NOT NULL COMMENT '交易订单编号', 
	order_version INTEGER NOT NULL COMMENT '变更后订单版本', 
	action VARCHAR(32) NOT NULL COMMENT '交易动作', 
	from_state VARCHAR(16) COMMENT '原订单状态', 
	to_state VARCHAR(16) NOT NULL COMMENT '新订单状态', 
	actor_type VARCHAR(16) NOT NULL COMMENT '触发方', 
	actor_id BIGINT COMMENT '实际经办人编号', 
	refund_id BIGINT COMMENT '交易申请编号', 
	event_no VARCHAR(32) COMMENT '支付事件号', 
	occurred_at DATETIME NOT NULL COMMENT '发生时间', 
	reason VARCHAR(256) COMMENT '办理原因或审批凭据号', 
	event_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND event_no IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '支付事件标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_tr_l_order FOREIGN KEY(order_id) REFERENCES trade_order (id), 
	CONSTRAINT uq_tr_l_ver UNIQUE (order_id, order_version), 
	CONSTRAINT uq_tr_l_event UNIQUE (event_no, event_key), 
	CONSTRAINT ck_tr_l_version CHECK ((action = 'CREATE' AND order_version = 1 AND from_state IS NULL AND to_state = 'WAIT_PAY') OR (action <> 'CREATE' AND order_version > 1 AND from_state IS NOT NULL AND from_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED'))), 
	CONSTRAINT ck_tr_l_state CHECK (to_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED','CANCELLED','REFUNDED')), 
	CONSTRAINT ck_tr_l_actor CHECK ((actor_type IN ('MEMBER','ADMIN') AND actor_id IS NOT NULL AND actor_id > 0) OR (actor_type IN ('JOB','PAY_NOTICE') AND actor_id IS NULL)), 
	CONSTRAINT ck_tr_l_notice CHECK ((actor_type = 'PAY_NOTICE' AND action IN ('PAID','REFUNDED') AND event_no IS NOT NULL) OR (actor_type <> 'PAY_NOTICE' AND action NOT IN ('PAID','REFUNDED') AND event_no IS NULL)), 
	CONSTRAINT ck_tr_l_refund CHECK ((action IN ('APPLY','REJECT','APPROVE','REFUNDED') AND refund_id IS NOT NULL AND refund_id > 0) OR (action IN ('CREATE','CANCEL','PAID','CLAIM','RELEASE','SHIP','COMPLETE','RECEIVE','AUTO_RECEIVE') AND refund_id IS NULL))
)COMMENT='交易订单时间线' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- trade_refund：整单退款申请
CREATE TABLE trade_refund (
	order_id BIGINT NOT NULL COMMENT '交易订单编号', 
	biz_refund_no VARCHAR(32) NOT NULL COMMENT '业务退款号及申请键', 
	amount_fen BIGINT NOT NULL COMMENT '原实收全额（分）', 
	request_reason VARCHAR(256) NOT NULL COMMENT '申请原因', 
	state VARCHAR(16) NOT NULL COMMENT '售后状态', 
	version INTEGER NOT NULL COMMENT '申请版本', 
	reviewer_id BIGINT COMMENT '审核人编号', 
	reviewed_at DATETIME COMMENT '审核时间', 
	review_note VARCHAR(256) COMMENT '审核说明', 
	evidence_ref VARCHAR(64) COMMENT '退回验收或撤权凭据号', 
	reason_code VARCHAR(32) COMMENT '退款原因码', 
	approved_pay_version INTEGER COMMENT '批准时支付主单版本', 
	pay_refund_id BIGINT COMMENT '退款到账时登记的支付退款编号', 
	refunded_at DATETIME COMMENT '退款成功时间', 
	live_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND state IN ('REQUESTED', 'APPROVED', 'SUCCESS')) THEN 1 ELSE NULL END) COMMENT '活动或成功申请标记', 
	pay_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND pay_refund_id IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '支付退款标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_tr_r_order FOREIGN KEY(order_id) REFERENCES trade_order (id), 
	CONSTRAINT uq_tr_r_no UNIQUE (biz_refund_no), 
	CONSTRAINT uq_tr_r_live UNIQUE (order_id, live_key), 
	CONSTRAINT uq_tr_r_pay UNIQUE (pay_refund_id, pay_key), 
	CONSTRAINT ck_tr_r_amount CHECK (amount_fen BETWEEN 1 AND 9999999999), 
	CONSTRAINT ck_tr_r_request CHECK (version > 0 AND length(trim(request_reason)) > 0), 
	CONSTRAINT ck_tr_r_state CHECK (state IN ('REQUESTED','REJECTED','APPROVED','SUCCESS')), 
	CONSTRAINT ck_tr_r_review CHECK ((state = 'REQUESTED' AND reviewer_id IS NULL AND reviewed_at IS NULL AND review_note IS NULL) OR (state <> 'REQUESTED' AND reviewer_id IS NOT NULL AND reviewer_id > 0 AND reviewed_at IS NOT NULL AND (state <> 'REJECTED' OR (review_note IS NOT NULL AND length(trim(review_note)) > 0)))), 
	CONSTRAINT ck_tr_r_approval CHECK ((state IN ('APPROVED','SUCCESS') AND approved_pay_version IS NOT NULL AND approved_pay_version > 0 AND reason_code IS NOT NULL AND reason_code IN ('CUSTOMER_REQUEST','ORDER_ERROR')) OR (state NOT IN ('APPROVED','SUCCESS') AND approved_pay_version IS NULL AND reason_code IS NULL AND evidence_ref IS NULL)), 
	CONSTRAINT ck_tr_r_success CHECK ((state = 'SUCCESS' AND pay_refund_id IS NOT NULL AND pay_refund_id > 0 AND refunded_at IS NOT NULL) OR (state <> 'SUCCESS' AND pay_refund_id IS NULL AND refunded_at IS NULL))
)COMMENT='整单退款申请' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_tr_r_order ON trade_refund (order_id, id);
CREATE INDEX ix_tr_r_state ON trade_refund (state, create_time, id);
