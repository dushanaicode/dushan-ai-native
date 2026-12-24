-- module_crm 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- crm_bpm_rule：标收审批规则
CREATE TABLE crm_bpm_rule (
	biz_type VARCHAR(32) NOT NULL COMMENT '业务类型', 
	version INTEGER NOT NULL COMMENT '规则版本', 
	enabled BOOL NOT NULL COMMENT '启用审批', 
	first_user_ids JSON NOT NULL COMMENT '第一道审批人', 
	threshold_fen BIGINT COMMENT '加审分界点（分）', 
	second_user_ids JSON NOT NULL COMMENT '第二道审批人', 
	cc_user_ids JSON NOT NULL COMMENT '结果抄送人', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_bpm_rule_biz UNIQUE (biz_type)
)COMMENT='标收审批规则' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- crm_customer：客户档案
CREATE TABLE crm_customer (
	name VARCHAR(128) NOT NULL COMMENT '个人或公司名称', 
	source VARCHAR(64) COMMENT '来源', 
	stage VARCHAR(12) NOT NULL COMMENT '阶段（LEAD、CUSTOMER）', 
	converted_at DATETIME COMMENT '首次转客时间（UTC）', 
	next_follow_date DATE COMMENT '当前回访日', 
	version INTEGER NOT NULL COMMENT '档案版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id)
)COMMENT='客户档案' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_crm_customer_follow ON crm_customer (next_follow_date, id);
CREATE INDEX ix_crm_customer_stage ON crm_customer (stage, id);


-- crm_contact：联系人
CREATE TABLE crm_contact (
	customer_id BIGINT NOT NULL COMMENT '档案编号', 
	name VARCHAR(64) NOT NULL COMMENT '姓名', 
	contact_method VARCHAR(128) NOT NULL COMMENT '联系方式', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_contact_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id)
)COMMENT='联系人' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_crm_contact_customer ON crm_contact (customer_id, id);


-- crm_follow_up：跟进记录
CREATE TABLE crm_follow_up (
	customer_id BIGINT NOT NULL COMMENT '档案编号', 
	content VARCHAR(1000) NOT NULL COMMENT '跟进内容', 
	next_follow_date DATE COMMENT '当次约定的回访日', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_follow_up_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id)
)COMMENT='跟进记录' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_crm_follow_up_customer ON crm_follow_up (customer_id, create_time, id);


-- crm_receivable：应收款
CREATE TABLE crm_receivable (
	customer_id BIGINT NOT NULL COMMENT '档案编号', 
	entry_no VARCHAR(36) NOT NULL COMMENT '唯一登记单号', 
	title VARCHAR(128) NOT NULL COMMENT '收款事项', 
	amount_fen BIGINT NOT NULL COMMENT '人民币金额（分）', 
	due_date DATE NOT NULL COMMENT '应收日', 
	state VARCHAR(12) NOT NULL COMMENT '状态（OPEN、RECEIVED、VOID）', 
	closed_at DATETIME COMMENT '标收或作废时间（UTC）', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_crm_receivable_customer FOREIGN KEY(customer_id) REFERENCES crm_customer (id), 
	CONSTRAINT uq_crm_receivable_entry UNIQUE (entry_no)
)COMMENT='应收款' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_crm_receivable_customer ON crm_receivable (customer_id, id);
CREATE INDEX ix_crm_receivable_state ON crm_receivable (state, due_date, id);


-- crm_bpm_instance：标收审批申请
CREATE TABLE crm_bpm_instance (
	biz_type VARCHAR(32) NOT NULL COMMENT '业务类型', 
	receivable_id BIGINT NOT NULL COMMENT '应收款编号', 
	starter_id BIGINT NOT NULL COMMENT '发起人', 
	request_id VARCHAR(36) NOT NULL COMMENT '送审请求标识', 
	rule_version INTEGER NOT NULL COMMENT '送审规则版本', 
	threshold_fen BIGINT COMMENT '加审分界点（分）', 
	second_user_ids JSON NOT NULL COMMENT '命中的第二道审批人', 
	cc_user_ids JSON NOT NULL COMMENT '结果抄送人', 
	customer_id BIGINT NOT NULL COMMENT '档案编号', 
	customer_name VARCHAR(128) NOT NULL COMMENT '送审时客户名称', 
	entry_no VARCHAR(36) NOT NULL COMMENT '登记单号', 
	title VARCHAR(128) NOT NULL COMMENT '收款事项', 
	amount_fen BIGINT NOT NULL COMMENT '人民币金额（分）', 
	due_date DATE NOT NULL COMMENT '应收日', 
	status VARCHAR(16) NOT NULL COMMENT '审批状态', 
	current_step SMALLINT COMMENT '当前步骤', 
	active_slot BIGINT NOT NULL COMMENT '在途为零，结束后为实例编号', 
	finished_at DATETIME COMMENT '结束时间（UTC）', 
	end_by BIGINT COMMENT '最终操作人', 
	end_reason VARCHAR(500) COMMENT '异常终止原因', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_inst_receivable FOREIGN KEY(receivable_id) REFERENCES crm_receivable (id), 
	CONSTRAINT uq_bpm_inst_request UNIQUE (starter_id, request_id), 
	CONSTRAINT uq_bpm_inst_slot UNIQUE (biz_type, receivable_id, active_slot)
)COMMENT='标收审批申请' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_bpm_inst_receivable ON crm_bpm_instance (receivable_id);
CREATE INDEX ix_bpm_inst_starter ON crm_bpm_instance (starter_id, create_time, id);


-- crm_bpm_cc：标收审批结果抄送
CREATE TABLE crm_bpm_cc (
	instance_id BIGINT NOT NULL COMMENT '审批实例编号', 
	user_id BIGINT NOT NULL COMMENT '抄送人', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_cc_inst FOREIGN KEY(instance_id) REFERENCES crm_bpm_instance (id), 
	CONSTRAINT uq_bpm_cc_user UNIQUE (instance_id, user_id)
)COMMENT='标收审批结果抄送' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_bpm_cc_user ON crm_bpm_cc (user_id, create_time, id);


-- crm_bpm_task：标收审批任务
CREATE TABLE crm_bpm_task (
	instance_id BIGINT NOT NULL COMMENT '审批实例编号', 
	step_no SMALLINT NOT NULL COMMENT '审批步骤', 
	assignee_id BIGINT NOT NULL COMMENT '受派人', 
	status VARCHAR(16) NOT NULL COMMENT '任务状态', 
	opinion VARCHAR(500) COMMENT '办理意见', 
	finished_at DATETIME COMMENT '结束时间（UTC）', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_bpm_task_inst FOREIGN KEY(instance_id) REFERENCES crm_bpm_instance (id), 
	CONSTRAINT uq_bpm_task_assignee UNIQUE (instance_id, step_no, assignee_id)
)COMMENT='标收审批任务' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_bpm_task_done ON crm_bpm_task (assignee_id, status, finished_at, id);
CREATE INDEX ix_bpm_task_todo ON crm_bpm_task (assignee_id, status, create_time, id);
