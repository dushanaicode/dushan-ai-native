-- module_im 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- im_agent_state：客服在岗租约
CREATE TABLE im_agent_state (
	agent_id BIGINT NOT NULL COMMENT '员工 ID', 
	accepting BOOL NOT NULL COMMENT '在岗', 
	lease_until DATETIME NOT NULL COMMENT '租约截止（UTC）', 
	lease_version INTEGER NOT NULL COMMENT '租约代次', 
	family_tag VARCHAR(64) NOT NULL COMMENT '当班会话族摘要', 
	last_assigned_no BIGINT COMMENT '最近接手次序', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_im_agent UNIQUE (agent_id)
)COMMENT='客服在岗租约' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_im_lease ON im_agent_state (accepting, lease_until);


-- im_config：IM 接待配置
CREATE TABLE im_config (
	id BIGINT NOT NULL COMMENT '固定主键', 
	assignment_mode VARCHAR(5) NOT NULL COMMENT '接待方式 claim / auto', 
	max_concurrent_per_agent INTEGER NOT NULL COMMENT '每名客服最大同时接待数', 
	version INTEGER NOT NULL COMMENT '配置版本', 
	dispatch_no BIGINT NOT NULL COMMENT '排队和接手序号', 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_im_config_id CHECK (id = 10500000020001)
)COMMENT='IM 接待配置' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- im_conversation：IM 会话
CREATE TABLE im_conversation (
	scope_key VARCHAR(46) NOT NULL COMMENT '单聊或会员客服唯一键', 
	last_seq BIGINT NOT NULL COMMENT '最后提交序号', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_im_conv_scope UNIQUE (scope_key)
)COMMENT='IM 会话' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- im_participant：IM 参与人
CREATE TABLE im_participant (
	conversation_id BIGINT NOT NULL COMMENT '会话 ID', 
	domain VARCHAR(6) NOT NULL COMMENT '账号域', 
	account_id BIGINT NOT NULL COMMENT '账号 ID', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_part_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_part_member UNIQUE (conversation_id, domain, account_id)
)COMMENT='IM 参与人' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_im_part_account ON im_participant (domain, account_id, conversation_id);


-- im_reception：客服接待段
CREATE TABLE im_reception (
	conversation_id BIGINT NOT NULL COMMENT '会话 ID', 
	round_no INTEGER NOT NULL COMMENT '进线轮次', 
	receiver_type VARCHAR(5) NOT NULL COMMENT '接待者类型 human / ai', 
	agent_id BIGINT NOT NULL COMMENT '客服 ID', 
	start_kind VARCHAR(16) NOT NULL COMMENT '接手方式', 
	started_at DATETIME NOT NULL COMMENT '开始时间（UTC）', 
	ended_at DATETIME COMMENT '结束时间（UTC）', 
	end_reason VARCHAR(32) COMMENT '结束原因', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_rec_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id)
)COMMENT='客服接待段' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_im_rec_round ON im_reception (conversation_id, round_no);


-- im_service_event：客服操作记录和历史分割线
CREATE TABLE im_service_event (
	conversation_id BIGINT NOT NULL COMMENT '会话 ID', 
	seq BIGINT NOT NULL COMMENT '会话内序号', 
	version INTEGER NOT NULL COMMENT '提交版本', 
	expected_version INTEGER NOT NULL COMMENT '请求时版本', 
	round_no INTEGER NOT NULL COMMENT '进线轮次', 
	event_type VARCHAR(16) NOT NULL COMMENT '动作', 
	operation_key VARCHAR(96) NOT NULL COMMENT '操作唯一键', 
	actor_type VARCHAR(6) NOT NULL COMMENT '操作主体 member / admin / system', 
	actor_id BIGINT COMMENT '操作人 ID，系统操作为空', 
	from_reception_id BIGINT COMMENT '原接待段 ID', 
	to_reception_id BIGINT COMMENT '新接待段 ID', 
	from_agent_id BIGINT COMMENT '来源客服 ID', 
	to_agent_id BIGINT COMMENT '目标客服 ID', 
	from_name VARCHAR(30) COMMENT '来源称谓快照', 
	to_name VARCHAR(30) COMMENT '目标称谓快照', 
	reason VARCHAR(32) COMMENT '内部原因', 
	event_time DATETIME NOT NULL COMMENT '事件时间（UTC）', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_evt_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_evt_seq UNIQUE (conversation_id, seq), 
	CONSTRAINT uq_im_evt_version UNIQUE (conversation_id, version), 
	CONSTRAINT uq_im_evt_key UNIQUE (operation_key)
)COMMENT='客服操作记录和历史分割线' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- im_service_session：会员客服当前状态
CREATE TABLE im_service_session (
	conversation_id BIGINT NOT NULL COMMENT '会话 ID', 
	member_id BIGINT NOT NULL COMMENT '会员 ID', 
	round_no INTEGER NOT NULL COMMENT '进线轮次', 
	state VARCHAR(7) NOT NULL COMMENT 'waiting / serving / ended', 
	version INTEGER NOT NULL COMMENT '接待版本', 
	queue_no BIGINT NOT NULL COMMENT '本轮队号', 
	queued_at DATETIME NOT NULL COMMENT '本轮进线时间（UTC）', 
	current_agent_id BIGINT COMMENT '当前客服 ID', 
	current_reception_id BIGINT COMMENT '当前接待段 ID', 
	ended_at DATETIME COMMENT '结束时间（UTC）', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_ss_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_ss_conv UNIQUE (conversation_id), 
	CONSTRAINT uq_im_ss_member UNIQUE (member_id), 
	CONSTRAINT uq_im_ss_queue UNIQUE (queue_no)
)COMMENT='会员客服当前状态' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_im_ss_active ON im_service_session (current_agent_id, state);
CREATE INDEX ix_im_ss_queue ON im_service_session (state, queue_no);


-- im_message：IM 消息
CREATE TABLE im_message (
	conversation_id BIGINT NOT NULL COMMENT '会话 ID', 
	seq BIGINT NOT NULL COMMENT '会话内序号', 
	sender_domain VARCHAR(6) NOT NULL COMMENT '发送账号域', 
	sender_id BIGINT NOT NULL COMMENT '发送账号 ID', 
	request_id VARCHAR(36) NOT NULL COMMENT '发送请求 UUID', 
	text TEXT NOT NULL COMMENT '纯文字原文', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_msg_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT fk_im_msg_sender FOREIGN KEY(conversation_id, sender_domain, sender_id) REFERENCES im_participant (conversation_id, domain, account_id), 
	CONSTRAINT uq_im_msg_seq UNIQUE (conversation_id, seq), 
	CONSTRAINT uq_im_msg_request UNIQUE (sender_domain, sender_id, request_id)
)COMMENT='IM 消息' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
