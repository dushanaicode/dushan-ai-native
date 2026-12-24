-- module_crm 建表脚本
-- 数据库方言：opengauss
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- crm_bpm_rule：标收审批规则
CREATE TABLE crm_bpm_rule (
	biz_type VARCHAR(32) NOT NULL, 
	version INTEGER NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	first_user_ids JSON NOT NULL, 
	threshold_fen BIGINT, 
	second_user_ids JSON NOT NULL, 
	cc_user_ids JSON NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_bpm_rule_biz UNIQUE (biz_type)
);
COMMENT ON TABLE crm_bpm_rule IS '标收审批规则';
COMMENT ON COLUMN crm_bpm_rule.biz_type IS '业务类型';
COMMENT ON COLUMN crm_bpm_rule.version IS '规则版本';
COMMENT ON COLUMN crm_bpm_rule.enabled IS '启用审批';
COMMENT ON COLUMN crm_bpm_rule.first_user_ids IS '第一道审批人';
COMMENT ON COLUMN crm_bpm_rule.threshold_fen IS '加审分界点（分）';
COMMENT ON COLUMN crm_bpm_rule.second_user_ids IS '第二道审批人';
COMMENT ON COLUMN crm_bpm_rule.cc_user_ids IS '结果抄送人';
COMMENT ON COLUMN crm_bpm_rule.id IS '主键 ID';
COMMENT ON COLUMN crm_bpm_rule.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_bpm_rule.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_bpm_rule.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_bpm_rule.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_bpm_rule.deleted IS '是否已删除';


-- crm_customer：客户档案
CREATE TABLE crm_customer (
	name VARCHAR(128) NOT NULL, 
	source VARCHAR(64), 
	stage VARCHAR(12) NOT NULL, 
	converted_at TIMESTAMP WITHOUT TIME ZONE, 
	next_follow_date DATE, 
	version INTEGER NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_crm_customer_follow ON crm_customer (next_follow_date, id);
CREATE INDEX ix_crm_customer_stage ON crm_customer (stage, id);
COMMENT ON TABLE crm_customer IS '客户档案';
COMMENT ON COLUMN crm_customer.name IS '个人或公司名称';
COMMENT ON COLUMN crm_customer.source IS '来源';
COMMENT ON COLUMN crm_customer.stage IS '阶段（LEAD、CUSTOMER）';
COMMENT ON COLUMN crm_customer.converted_at IS '首次转客时间（UTC）';
COMMENT ON COLUMN crm_customer.next_follow_date IS '当前回访日';
COMMENT ON COLUMN crm_customer.version IS '档案版本';
COMMENT ON COLUMN crm_customer.id IS '主键 ID';
COMMENT ON COLUMN crm_customer.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_customer.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_customer.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_customer.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_customer.deleted IS '是否已删除';


-- crm_contact：联系人
CREATE TABLE crm_contact (
	customer_id BIGINT NOT NULL, 
	name VARCHAR(64) NOT NULL, 
	contact_method VARCHAR(128) NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_contact_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id)
);
CREATE INDEX ix_crm_contact_customer ON crm_contact (customer_id, id);
COMMENT ON TABLE crm_contact IS '联系人';
COMMENT ON COLUMN crm_contact.customer_id IS '档案编号';
COMMENT ON COLUMN crm_contact.name IS '姓名';
COMMENT ON COLUMN crm_contact.contact_method IS '联系方式';
COMMENT ON COLUMN crm_contact.id IS '主键 ID';
COMMENT ON COLUMN crm_contact.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_contact.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_contact.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_contact.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_contact.deleted IS '是否已删除';


-- crm_follow_up：跟进记录
CREATE TABLE crm_follow_up (
	customer_id BIGINT NOT NULL, 
	content VARCHAR(1000) NOT NULL, 
	next_follow_date DATE, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_follow_up_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id)
);
CREATE INDEX ix_crm_follow_up_customer ON crm_follow_up (customer_id, create_time, id);
COMMENT ON TABLE crm_follow_up IS '跟进记录';
COMMENT ON COLUMN crm_follow_up.customer_id IS '档案编号';
COMMENT ON COLUMN crm_follow_up.content IS '跟进内容';
COMMENT ON COLUMN crm_follow_up.next_follow_date IS '当次约定的回访日';
COMMENT ON COLUMN crm_follow_up.id IS '主键 ID';
COMMENT ON COLUMN crm_follow_up.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_follow_up.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_follow_up.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_follow_up.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_follow_up.deleted IS '是否已删除';


-- crm_receivable：应收款
CREATE TABLE crm_receivable (
	customer_id BIGINT NOT NULL, 
	entry_no VARCHAR(36) NOT NULL, 
	title VARCHAR(128) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	due_date DATE NOT NULL, 
	state VARCHAR(12) NOT NULL, 
	closed_at TIMESTAMP WITHOUT TIME ZONE, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_receivable_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id), 
	CONSTRAINT uq_crm_receivable_entry UNIQUE (entry_no)
);
CREATE INDEX ix_crm_receivable_customer ON crm_receivable (customer_id, id);
CREATE INDEX ix_crm_receivable_state ON crm_receivable (state, due_date, id);
COMMENT ON TABLE crm_receivable IS '应收款';
COMMENT ON COLUMN crm_receivable.customer_id IS '档案编号';
COMMENT ON COLUMN crm_receivable.entry_no IS '唯一登记单号';
COMMENT ON COLUMN crm_receivable.title IS '收款事项';
COMMENT ON COLUMN crm_receivable.amount_fen IS '人民币金额（分）';
COMMENT ON COLUMN crm_receivable.due_date IS '应收日';
COMMENT ON COLUMN crm_receivable.state IS '状态（OPEN、RECEIVED、VOID）';
COMMENT ON COLUMN crm_receivable.closed_at IS '标收或作废时间（UTC）';
COMMENT ON COLUMN crm_receivable.id IS '主键 ID';
COMMENT ON COLUMN crm_receivable.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_receivable.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_receivable.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_receivable.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_receivable.deleted IS '是否已删除';


-- crm_bpm_instance：标收审批申请
CREATE TABLE crm_bpm_instance (
	biz_type VARCHAR(32) NOT NULL, 
	receivable_id BIGINT NOT NULL, 
	starter_id BIGINT NOT NULL, 
	request_id VARCHAR(36) NOT NULL, 
	rule_version INTEGER NOT NULL, 
	threshold_fen BIGINT, 
	second_user_ids JSON NOT NULL, 
	cc_user_ids JSON NOT NULL, 
	customer_id BIGINT NOT NULL, 
	customer_name VARCHAR(128) NOT NULL, 
	entry_no VARCHAR(36) NOT NULL, 
	title VARCHAR(128) NOT NULL, 
	amount_fen BIGINT NOT NULL, 
	due_date DATE NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	current_step SMALLINT, 
	active_slot BIGINT NOT NULL, 
	finished_at TIMESTAMP WITHOUT TIME ZONE, 
	end_by BIGINT, 
	end_reason VARCHAR(500), 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_inst_receivable FOREIGN KEY(receivable_id) REFERENCES crm_receivable (id), 
	CONSTRAINT uq_bpm_inst_request UNIQUE (starter_id, request_id), 
	CONSTRAINT uq_bpm_inst_slot UNIQUE (biz_type, receivable_id, active_slot)
);
CREATE INDEX ix_bpm_inst_receivable ON crm_bpm_instance (receivable_id);
CREATE INDEX ix_bpm_inst_starter ON crm_bpm_instance (starter_id, create_time, id);
COMMENT ON TABLE crm_bpm_instance IS '标收审批申请';
COMMENT ON COLUMN crm_bpm_instance.biz_type IS '业务类型';
COMMENT ON COLUMN crm_bpm_instance.receivable_id IS '应收款编号';
COMMENT ON COLUMN crm_bpm_instance.starter_id IS '发起人';
COMMENT ON COLUMN crm_bpm_instance.request_id IS '送审请求标识';
COMMENT ON COLUMN crm_bpm_instance.rule_version IS '送审规则版本';
COMMENT ON COLUMN crm_bpm_instance.threshold_fen IS '加审分界点（分）';
COMMENT ON COLUMN crm_bpm_instance.second_user_ids IS '命中的第二道审批人';
COMMENT ON COLUMN crm_bpm_instance.cc_user_ids IS '结果抄送人';
COMMENT ON COLUMN crm_bpm_instance.customer_id IS '档案编号';
COMMENT ON COLUMN crm_bpm_instance.customer_name IS '送审时客户名称';
COMMENT ON COLUMN crm_bpm_instance.entry_no IS '登记单号';
COMMENT ON COLUMN crm_bpm_instance.title IS '收款事项';
COMMENT ON COLUMN crm_bpm_instance.amount_fen IS '人民币金额（分）';
COMMENT ON COLUMN crm_bpm_instance.due_date IS '应收日';
COMMENT ON COLUMN crm_bpm_instance.status IS '审批状态';
COMMENT ON COLUMN crm_bpm_instance.current_step IS '当前步骤';
COMMENT ON COLUMN crm_bpm_instance.active_slot IS '在途为零，结束后为实例编号';
COMMENT ON COLUMN crm_bpm_instance.finished_at IS '结束时间（UTC）';
COMMENT ON COLUMN crm_bpm_instance.end_by IS '最终操作人';
COMMENT ON COLUMN crm_bpm_instance.end_reason IS '异常终止原因';
COMMENT ON COLUMN crm_bpm_instance.id IS '主键 ID';
COMMENT ON COLUMN crm_bpm_instance.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_bpm_instance.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_bpm_instance.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_bpm_instance.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_bpm_instance.deleted IS '是否已删除';


-- crm_bpm_cc：标收审批结果抄送
CREATE TABLE crm_bpm_cc (
	instance_id BIGINT NOT NULL, 
	user_id BIGINT NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_cc_inst FOREIGN KEY(instance_id) REFERENCES crm_bpm_instance (id), 
	CONSTRAINT uq_bpm_cc_user UNIQUE (instance_id, user_id)
);
CREATE INDEX ix_bpm_cc_user ON crm_bpm_cc (user_id, create_time, id);
COMMENT ON TABLE crm_bpm_cc IS '标收审批结果抄送';
COMMENT ON COLUMN crm_bpm_cc.instance_id IS '审批实例编号';
COMMENT ON COLUMN crm_bpm_cc.user_id IS '抄送人';
COMMENT ON COLUMN crm_bpm_cc.id IS '主键 ID';
COMMENT ON COLUMN crm_bpm_cc.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_bpm_cc.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_bpm_cc.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_bpm_cc.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_bpm_cc.deleted IS '是否已删除';


-- crm_bpm_task：标收审批任务
CREATE TABLE crm_bpm_task (
	instance_id BIGINT NOT NULL, 
	step_no SMALLINT NOT NULL, 
	assignee_id BIGINT NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	opinion VARCHAR(500), 
	finished_at TIMESTAMP WITHOUT TIME ZONE, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_task_inst FOREIGN KEY(instance_id) REFERENCES crm_bpm_instance (id), 
	CONSTRAINT uq_bpm_task_assignee UNIQUE (instance_id, step_no, assignee_id)
);
CREATE INDEX ix_bpm_task_done ON crm_bpm_task (assignee_id, status, finished_at, id);
CREATE INDEX ix_bpm_task_todo ON crm_bpm_task (assignee_id, status, create_time, id);
COMMENT ON TABLE crm_bpm_task IS '标收审批任务';
COMMENT ON COLUMN crm_bpm_task.instance_id IS '审批实例编号';
COMMENT ON COLUMN crm_bpm_task.step_no IS '审批步骤';
COMMENT ON COLUMN crm_bpm_task.assignee_id IS '受派人';
COMMENT ON COLUMN crm_bpm_task.status IS '任务状态';
COMMENT ON COLUMN crm_bpm_task.opinion IS '办理意见';
COMMENT ON COLUMN crm_bpm_task.finished_at IS '结束时间（UTC）';
COMMENT ON COLUMN crm_bpm_task.id IS '主键 ID';
COMMENT ON COLUMN crm_bpm_task.creator IS '创建者账号 ID';
COMMENT ON COLUMN crm_bpm_task.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN crm_bpm_task.updater IS '更新者账号 ID';
COMMENT ON COLUMN crm_bpm_task.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN crm_bpm_task.deleted IS '是否已删除';
