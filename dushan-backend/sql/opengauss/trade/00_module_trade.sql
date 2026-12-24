-- module_trade 建表脚本
-- 数据库方言：opengauss
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- trade_order：交易订单
CREATE TABLE trade_order (
	order_no VARCHAR(32) NOT NULL, 
	member_id BIGINT NOT NULL, 
	pay_order_id BIGINT NOT NULL, 
	spu_id BIGINT NOT NULL, 
	sku_id BIGINT NOT NULL, 
	spu_version INTEGER NOT NULL, 
	product_name VARCHAR(128) NOT NULL, 
	spec_key VARCHAR(120) NOT NULL, 
	spec_text VARCHAR(512), 
	fulfillment_type VARCHAR(16) NOT NULL, 
	quantity INTEGER NOT NULL, 
	unit_price_fen BIGINT NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	version INTEGER NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	next_check_at TIMESTAMP WITHOUT TIME ZONE, 
	paid_at TIMESTAMP WITHOUT TIME ZONE, 
	cancelled_at TIMESTAMP WITHOUT TIME ZONE, 
	delivery_target VARCHAR(128), 
	receiver_name VARCHAR(32), 
	receiver_mobile VARCHAR(32), 
	receiver_address VARCHAR(512), 
	claimed_by BIGINT, 
	claimed_at TIMESTAMP WITHOUT TIME ZONE, 
	carrier VARCHAR(64), 
	tracking_no VARCHAR(64), 
	shipped_at TIMESTAMP WITHOUT TIME ZONE, 
	auto_receive_at TIMESTAMP WITHOUT TIME ZONE, 
	delivery_ref VARCHAR(64), 
	delivery_note VARCHAR(256), 
	completed_at TIMESTAMP WITHOUT TIME ZONE, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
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
);
CREATE INDEX ix_tr_o_due ON trade_order (state, next_check_at, id);
CREATE INDEX ix_tr_o_member ON trade_order (member_id, create_time, id);
CREATE INDEX ix_tr_o_state ON trade_order (state, create_time, id);
COMMENT ON TABLE trade_order IS '交易订单';
COMMENT ON COLUMN trade_order.order_no IS '交易单号及购买请求键';
COMMENT ON COLUMN trade_order.member_id IS '会员编号';
COMMENT ON COLUMN trade_order.pay_order_id IS '支付主单编号';
COMMENT ON COLUMN trade_order.spu_id IS '商品编号';
COMMENT ON COLUMN trade_order.sku_id IS '规格组合编号';
COMMENT ON COLUMN trade_order.spu_version IS '确认时商品版本';
COMMENT ON COLUMN trade_order.product_name IS '成交商品名称';
COMMENT ON COLUMN trade_order.spec_key IS '规格组合键';
COMMENT ON COLUMN trade_order.spec_text IS '成交规格说明';
COMMENT ON COLUMN trade_order.fulfillment_type IS '交付方式';
COMMENT ON COLUMN trade_order.quantity IS '成交数量';
COMMENT ON COLUMN trade_order.unit_price_fen IS '成交单价（分）';
COMMENT ON COLUMN trade_order.amount_fen IS '订单总额（分）';
COMMENT ON COLUMN trade_order.currency IS '币种';
COMMENT ON COLUMN trade_order.state IS '订单状态';
COMMENT ON COLUMN trade_order.version IS '订单版本';
COMMENT ON COLUMN trade_order.expires_at IS '支付截止时间';
COMMENT ON COLUMN trade_order.next_check_at IS '下一次核对时间';
COMMENT ON COLUMN trade_order.paid_at IS '付款时间';
COMMENT ON COLUMN trade_order.cancelled_at IS '取消时间';
COMMENT ON COLUMN trade_order.delivery_target IS '开通对象';
COMMENT ON COLUMN trade_order.receiver_name IS '收件人';
COMMENT ON COLUMN trade_order.receiver_mobile IS '收件电话';
COMMENT ON COLUMN trade_order.receiver_address IS '收件地址';
COMMENT ON COLUMN trade_order.claimed_by IS '领取人编号';
COMMENT ON COLUMN trade_order.claimed_at IS '领取时间';
COMMENT ON COLUMN trade_order.carrier IS '承运方';
COMMENT ON COLUMN trade_order.tracking_no IS '运单号';
COMMENT ON COLUMN trade_order.shipped_at IS '发货时间';
COMMENT ON COLUMN trade_order.auto_receive_at IS '自动确认期限';
COMMENT ON COLUMN trade_order.delivery_ref IS '开通凭据号';
COMMENT ON COLUMN trade_order.delivery_note IS '开通说明';
COMMENT ON COLUMN trade_order.completed_at IS '完成时间';
COMMENT ON COLUMN trade_order.id IS '主键 ID';
COMMENT ON COLUMN trade_order.creator IS '创建者账号 ID';
COMMENT ON COLUMN trade_order.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN trade_order.updater IS '更新者账号 ID';
COMMENT ON COLUMN trade_order.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN trade_order.deleted IS '是否已删除';


-- trade_order_log：交易订单时间线
CREATE TABLE trade_order_log (
	order_id BIGINT NOT NULL, 
	order_version INTEGER NOT NULL, 
	action VARCHAR(32) NOT NULL, 
	from_state VARCHAR(16), 
	to_state VARCHAR(16) NOT NULL, 
	actor_type VARCHAR(16) NOT NULL, 
	actor_id BIGINT, 
	refund_id BIGINT, 
	event_no VARCHAR(32), 
	occurred_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	reason VARCHAR(256), 
	event_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND event_no IS NOT NULL) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_tr_l_order FOREIGN KEY(order_id) REFERENCES trade_order (id), 
	CONSTRAINT uq_tr_l_ver UNIQUE (order_id, order_version), 
	CONSTRAINT uq_tr_l_event UNIQUE (event_no, event_key), 
	CONSTRAINT ck_tr_l_version CHECK ((action = 'CREATE' AND order_version = 1 AND from_state IS NULL AND to_state = 'WAIT_PAY') OR (action <> 'CREATE' AND order_version > 1 AND from_state IS NOT NULL AND from_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED'))), 
	CONSTRAINT ck_tr_l_state CHECK (to_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED','CANCELLED','REFUNDED')), 
	CONSTRAINT ck_tr_l_actor CHECK ((actor_type IN ('MEMBER','ADMIN') AND actor_id IS NOT NULL AND actor_id > 0) OR (actor_type IN ('JOB','PAY_NOTICE') AND actor_id IS NULL)), 
	CONSTRAINT ck_tr_l_notice CHECK ((actor_type = 'PAY_NOTICE' AND action IN ('PAID','REFUNDED') AND event_no IS NOT NULL) OR (actor_type <> 'PAY_NOTICE' AND action NOT IN ('PAID','REFUNDED') AND event_no IS NULL)), 
	CONSTRAINT ck_tr_l_refund CHECK ((action IN ('APPLY','REJECT','APPROVE','REFUNDED') AND refund_id IS NOT NULL AND refund_id > 0) OR (action IN ('CREATE','CANCEL','PAID','CLAIM','RELEASE','SHIP','COMPLETE','RECEIVE','AUTO_RECEIVE') AND refund_id IS NULL))
);
COMMENT ON TABLE trade_order_log IS '交易订单时间线';
COMMENT ON COLUMN trade_order_log.order_id IS '交易订单编号';
COMMENT ON COLUMN trade_order_log.order_version IS '变更后订单版本';
COMMENT ON COLUMN trade_order_log.action IS '交易动作';
COMMENT ON COLUMN trade_order_log.from_state IS '原订单状态';
COMMENT ON COLUMN trade_order_log.to_state IS '新订单状态';
COMMENT ON COLUMN trade_order_log.actor_type IS '触发方';
COMMENT ON COLUMN trade_order_log.actor_id IS '实际经办人编号';
COMMENT ON COLUMN trade_order_log.refund_id IS '交易申请编号';
COMMENT ON COLUMN trade_order_log.event_no IS '支付事件号';
COMMENT ON COLUMN trade_order_log.occurred_at IS '发生时间';
COMMENT ON COLUMN trade_order_log.reason IS '办理原因或审批凭据号';
COMMENT ON COLUMN trade_order_log.event_key IS '支付事件标记';
COMMENT ON COLUMN trade_order_log.id IS '主键 ID';
COMMENT ON COLUMN trade_order_log.creator IS '创建者账号 ID';
COMMENT ON COLUMN trade_order_log.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN trade_order_log.updater IS '更新者账号 ID';
COMMENT ON COLUMN trade_order_log.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN trade_order_log.deleted IS '是否已删除';


-- trade_refund：整单退款申请
CREATE TABLE trade_refund (
	order_id BIGINT NOT NULL, 
	biz_refund_no VARCHAR(32) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	request_reason VARCHAR(256) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	version INTEGER NOT NULL, 
	reviewer_id BIGINT, 
	reviewed_at TIMESTAMP WITHOUT TIME ZONE, 
	review_note VARCHAR(256), 
	evidence_ref VARCHAR(64), 
	reason_code VARCHAR(32), 
	approved_pay_version INTEGER, 
	pay_refund_id BIGINT, 
	refunded_at TIMESTAMP WITHOUT TIME ZONE, 
	live_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND state IN ('REQUESTED', 'APPROVED', 'SUCCESS')) THEN 1 ELSE NULL END) STORED, 
	pay_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND pay_refund_id IS NOT NULL) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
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
);
CREATE INDEX ix_tr_r_order ON trade_refund (order_id, id);
CREATE INDEX ix_tr_r_state ON trade_refund (state, create_time, id);
COMMENT ON TABLE trade_refund IS '整单退款申请';
COMMENT ON COLUMN trade_refund.order_id IS '交易订单编号';
COMMENT ON COLUMN trade_refund.biz_refund_no IS '业务退款号及申请键';
COMMENT ON COLUMN trade_refund.amount_fen IS '原实收全额（分）';
COMMENT ON COLUMN trade_refund.request_reason IS '申请原因';
COMMENT ON COLUMN trade_refund.state IS '售后状态';
COMMENT ON COLUMN trade_refund.version IS '申请版本';
COMMENT ON COLUMN trade_refund.reviewer_id IS '审核人编号';
COMMENT ON COLUMN trade_refund.reviewed_at IS '审核时间';
COMMENT ON COLUMN trade_refund.review_note IS '审核说明';
COMMENT ON COLUMN trade_refund.evidence_ref IS '退回验收或撤权凭据号';
COMMENT ON COLUMN trade_refund.reason_code IS '退款原因码';
COMMENT ON COLUMN trade_refund.approved_pay_version IS '批准时支付主单版本';
COMMENT ON COLUMN trade_refund.pay_refund_id IS '退款到账时登记的支付退款编号';
COMMENT ON COLUMN trade_refund.refunded_at IS '退款成功时间';
COMMENT ON COLUMN trade_refund.live_key IS '活动或成功申请标记';
COMMENT ON COLUMN trade_refund.pay_key IS '支付退款标记';
COMMENT ON COLUMN trade_refund.id IS '主键 ID';
COMMENT ON COLUMN trade_refund.creator IS '创建者账号 ID';
COMMENT ON COLUMN trade_refund.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN trade_refund.updater IS '更新者账号 ID';
COMMENT ON COLUMN trade_refund.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN trade_refund.deleted IS '是否已删除';
