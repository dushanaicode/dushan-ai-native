-- module_im 建表脚本
-- 数据库方言：opengauss
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- im_agent_state：客服在岗租约
CREATE TABLE im_agent_state (
	agent_id BIGINT NOT NULL, 
	accepting BOOLEAN NOT NULL, 
	lease_until TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	lease_version INTEGER NOT NULL, 
	family_tag VARCHAR(64) NOT NULL, 
	last_assigned_no BIGINT, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_im_agent UNIQUE (agent_id)
);
CREATE INDEX ix_im_lease ON im_agent_state (accepting, lease_until);
COMMENT ON TABLE im_agent_state IS '客服在岗租约';
COMMENT ON COLUMN im_agent_state.agent_id IS '员工 ID';
COMMENT ON COLUMN im_agent_state.accepting IS '在岗';
COMMENT ON COLUMN im_agent_state.lease_until IS '租约截止（UTC）';
COMMENT ON COLUMN im_agent_state.lease_version IS '租约代次';
COMMENT ON COLUMN im_agent_state.family_tag IS '当班会话族摘要';
COMMENT ON COLUMN im_agent_state.last_assigned_no IS '最近接手次序';
COMMENT ON COLUMN im_agent_state.id IS '主键 ID';
COMMENT ON COLUMN im_agent_state.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_agent_state.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_agent_state.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_agent_state.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_agent_state.deleted IS '是否已删除';


-- im_config：IM 接待配置
CREATE TABLE im_config (
	id BIGINT NOT NULL, 
	assignment_mode VARCHAR(5) NOT NULL, 
	max_concurrent_per_agent INTEGER NOT NULL, 
	version INTEGER NOT NULL, 
	dispatch_no BIGINT NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_im_config_id CHECK (id = 10500000020001)
);
COMMENT ON TABLE im_config IS 'IM 接待配置';
COMMENT ON COLUMN im_config.id IS '固定主键';
COMMENT ON COLUMN im_config.assignment_mode IS '接待方式 claim / auto';
COMMENT ON COLUMN im_config.max_concurrent_per_agent IS '每名客服最大同时接待数';
COMMENT ON COLUMN im_config.version IS '配置版本';
COMMENT ON COLUMN im_config.dispatch_no IS '排队和接手序号';
COMMENT ON COLUMN im_config.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_config.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_config.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_config.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_config.deleted IS '是否已删除';


-- im_conversation：IM 会话
CREATE TABLE im_conversation (
	scope_key VARCHAR(46) NOT NULL, 
	last_seq BIGINT NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_im_conv_scope UNIQUE (scope_key)
);
COMMENT ON TABLE im_conversation IS 'IM 会话';
COMMENT ON COLUMN im_conversation.scope_key IS '单聊或会员客服唯一键';
COMMENT ON COLUMN im_conversation.last_seq IS '最后提交序号';
COMMENT ON COLUMN im_conversation.id IS '主键 ID';
COMMENT ON COLUMN im_conversation.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_conversation.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_conversation.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_conversation.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_conversation.deleted IS '是否已删除';


-- im_participant：IM 参与人
CREATE TABLE im_participant (
	conversation_id BIGINT NOT NULL, 
	domain VARCHAR(6) NOT NULL, 
	account_id BIGINT NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_part_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_part_member UNIQUE (conversation_id, domain, account_id)
);
CREATE INDEX ix_im_part_account ON im_participant (domain, account_id, conversation_id);
COMMENT ON TABLE im_participant IS 'IM 参与人';
COMMENT ON COLUMN im_participant.conversation_id IS '会话 ID';
COMMENT ON COLUMN im_participant.domain IS '账号域';
COMMENT ON COLUMN im_participant.account_id IS '账号 ID';
COMMENT ON COLUMN im_participant.id IS '主键 ID';
COMMENT ON COLUMN im_participant.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_participant.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_participant.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_participant.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_participant.deleted IS '是否已删除';


-- im_reception：客服接待段
CREATE TABLE im_reception (
	conversation_id BIGINT NOT NULL, 
	round_no INTEGER NOT NULL, 
	receiver_type VARCHAR(5) NOT NULL, 
	agent_id BIGINT NOT NULL, 
	start_kind VARCHAR(16) NOT NULL, 
	started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	ended_at TIMESTAMP WITHOUT TIME ZONE, 
	end_reason VARCHAR(32), 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_rec_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id)
);
CREATE INDEX ix_im_rec_round ON im_reception (conversation_id, round_no);
COMMENT ON TABLE im_reception IS '客服接待段';
COMMENT ON COLUMN im_reception.conversation_id IS '会话 ID';
COMMENT ON COLUMN im_reception.round_no IS '进线轮次';
COMMENT ON COLUMN im_reception.receiver_type IS '接待者类型 human / ai';
COMMENT ON COLUMN im_reception.agent_id IS '客服 ID';
COMMENT ON COLUMN im_reception.start_kind IS '接手方式';
COMMENT ON COLUMN im_reception.started_at IS '开始时间（UTC）';
COMMENT ON COLUMN im_reception.ended_at IS '结束时间（UTC）';
COMMENT ON COLUMN im_reception.end_reason IS '结束原因';
COMMENT ON COLUMN im_reception.id IS '主键 ID';
COMMENT ON COLUMN im_reception.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_reception.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_reception.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_reception.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_reception.deleted IS '是否已删除';


-- im_service_event：客服操作记录和历史分割线
CREATE TABLE im_service_event (
	conversation_id BIGINT NOT NULL, 
	seq BIGINT NOT NULL, 
	version INTEGER NOT NULL, 
	expected_version INTEGER NOT NULL, 
	round_no INTEGER NOT NULL, 
	event_type VARCHAR(16) NOT NULL, 
	operation_key VARCHAR(96) NOT NULL, 
	actor_type VARCHAR(6) NOT NULL, 
	actor_id BIGINT, 
	from_reception_id BIGINT, 
	to_reception_id BIGINT, 
	from_agent_id BIGINT, 
	to_agent_id BIGINT, 
	from_name VARCHAR(30), 
	to_name VARCHAR(30), 
	reason VARCHAR(32), 
	event_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_evt_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_evt_seq UNIQUE (conversation_id, seq), 
	CONSTRAINT uq_im_evt_version UNIQUE (conversation_id, version), 
	CONSTRAINT uq_im_evt_key UNIQUE (operation_key)
);
COMMENT ON TABLE im_service_event IS '客服操作记录和历史分割线';
COMMENT ON COLUMN im_service_event.conversation_id IS '会话 ID';
COMMENT ON COLUMN im_service_event.seq IS '会话内序号';
COMMENT ON COLUMN im_service_event.version IS '提交版本';
COMMENT ON COLUMN im_service_event.expected_version IS '请求时版本';
COMMENT ON COLUMN im_service_event.round_no IS '进线轮次';
COMMENT ON COLUMN im_service_event.event_type IS '动作';
COMMENT ON COLUMN im_service_event.operation_key IS '操作唯一键';
COMMENT ON COLUMN im_service_event.actor_type IS '操作主体 member / admin / system';
COMMENT ON COLUMN im_service_event.actor_id IS '操作人 ID，系统操作为空';
COMMENT ON COLUMN im_service_event.from_reception_id IS '原接待段 ID';
COMMENT ON COLUMN im_service_event.to_reception_id IS '新接待段 ID';
COMMENT ON COLUMN im_service_event.from_agent_id IS '来源客服 ID';
COMMENT ON COLUMN im_service_event.to_agent_id IS '目标客服 ID';
COMMENT ON COLUMN im_service_event.from_name IS '来源称谓快照';
COMMENT ON COLUMN im_service_event.to_name IS '目标称谓快照';
COMMENT ON COLUMN im_service_event.reason IS '内部原因';
COMMENT ON COLUMN im_service_event.event_time IS '事件时间（UTC）';
COMMENT ON COLUMN im_service_event.id IS '主键 ID';
COMMENT ON COLUMN im_service_event.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_service_event.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_service_event.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_service_event.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_service_event.deleted IS '是否已删除';


-- im_service_session：会员客服当前状态
CREATE TABLE im_service_session (
	conversation_id BIGINT NOT NULL, 
	member_id BIGINT NOT NULL, 
	round_no INTEGER NOT NULL, 
	state VARCHAR(7) NOT NULL, 
	version INTEGER NOT NULL, 
	queue_no BIGINT NOT NULL, 
	queued_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	current_agent_id BIGINT, 
	current_reception_id BIGINT, 
	ended_at TIMESTAMP WITHOUT TIME ZONE, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_ss_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT uq_im_ss_conv UNIQUE (conversation_id), 
	CONSTRAINT uq_im_ss_member UNIQUE (member_id), 
	CONSTRAINT uq_im_ss_queue UNIQUE (queue_no)
);
CREATE INDEX ix_im_ss_active ON im_service_session (current_agent_id, state);
CREATE INDEX ix_im_ss_queue ON im_service_session (state, queue_no);
COMMENT ON TABLE im_service_session IS '会员客服当前状态';
COMMENT ON COLUMN im_service_session.conversation_id IS '会话 ID';
COMMENT ON COLUMN im_service_session.member_id IS '会员 ID';
COMMENT ON COLUMN im_service_session.round_no IS '进线轮次';
COMMENT ON COLUMN im_service_session.state IS 'waiting / serving / ended';
COMMENT ON COLUMN im_service_session.version IS '接待版本';
COMMENT ON COLUMN im_service_session.queue_no IS '本轮队号';
COMMENT ON COLUMN im_service_session.queued_at IS '本轮进线时间（UTC）';
COMMENT ON COLUMN im_service_session.current_agent_id IS '当前客服 ID';
COMMENT ON COLUMN im_service_session.current_reception_id IS '当前接待段 ID';
COMMENT ON COLUMN im_service_session.ended_at IS '结束时间（UTC）';
COMMENT ON COLUMN im_service_session.id IS '主键 ID';
COMMENT ON COLUMN im_service_session.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_service_session.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_service_session.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_service_session.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_service_session.deleted IS '是否已删除';


-- im_message：IM 消息
CREATE TABLE im_message (
	conversation_id BIGINT NOT NULL, 
	seq BIGINT NOT NULL, 
	sender_domain VARCHAR(6) NOT NULL, 
	sender_id BIGINT NOT NULL, 
	request_id VARCHAR(36) NOT NULL, 
	text TEXT NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_im_msg_conv FOREIGN KEY(conversation_id) REFERENCES im_conversation (id), 
	CONSTRAINT fk_im_msg_sender FOREIGN KEY(conversation_id, sender_domain, sender_id) REFERENCES im_participant (conversation_id, domain, account_id), 
	CONSTRAINT uq_im_msg_seq UNIQUE (conversation_id, seq), 
	CONSTRAINT uq_im_msg_request UNIQUE (sender_domain, sender_id, request_id)
);
COMMENT ON TABLE im_message IS 'IM 消息';
COMMENT ON COLUMN im_message.conversation_id IS '会话 ID';
COMMENT ON COLUMN im_message.seq IS '会话内序号';
COMMENT ON COLUMN im_message.sender_domain IS '发送账号域';
COMMENT ON COLUMN im_message.sender_id IS '发送账号 ID';
COMMENT ON COLUMN im_message.request_id IS '发送请求 UUID';
COMMENT ON COLUMN im_message.text IS '纯文字原文';
COMMENT ON COLUMN im_message.id IS '主键 ID';
COMMENT ON COLUMN im_message.creator IS '创建者账号 ID';
COMMENT ON COLUMN im_message.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN im_message.updater IS '更新者账号 ID';
COMMENT ON COLUMN im_message.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN im_message.deleted IS '是否已删除';
