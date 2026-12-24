-- module_ai 建表脚本
-- 数据库方言：dm
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- ai_provider：模型供应商
CREATE TABLE ai_provider (
	code VARCHAR2(32 CHAR) NOT NULL, 
	name VARCHAR2(64 CHAR) NOT NULL, 
	protocol VARCHAR2(32 CHAR) NOT NULL, 
	base_url VARCHAR2(255 CHAR) NOT NULL, 
	key_cipher TEXT NOT NULL, 
	key_kid VARCHAR2(32 CHAR) NOT NULL, 
	status SMALLINT NOT NULL, 
	version INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_ai_provider_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_ai_provider_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE UNIQUE INDEX uq_ai_provider_code ON ai_provider (code, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE ai_provider IS '模型供应商';
COMMENT ON COLUMN ai_provider.code IS '编码';
COMMENT ON COLUMN ai_provider.name IS '供应商名称';
COMMENT ON COLUMN ai_provider.protocol IS '协议';
COMMENT ON COLUMN ai_provider.base_url IS '规范地址';
COMMENT ON COLUMN ai_provider.key_cipher IS '凭据密文';
COMMENT ON COLUMN ai_provider.key_kid IS '密钥版本';
COMMENT ON COLUMN ai_provider.status IS '启用状态';
COMMENT ON COLUMN ai_provider.version IS '版本';
COMMENT ON COLUMN ai_provider.active_key IS '有效标记';
COMMENT ON COLUMN ai_provider.id IS '主键 ID';
COMMENT ON COLUMN ai_provider.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_provider.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_provider.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_provider.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_provider.deleted IS '是否已删除';


-- ai_tool_policy：接口授权策略
CREATE TABLE ai_tool_policy (
	scope_code VARCHAR2(16 CHAR) NOT NULL, 
	version INTEGER NOT NULL, 
	grants_json TEXT NOT NULL, 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_ai_tool_policy_scope_code CHECK (scope_code = 'admin'), 
	CONSTRAINT ck_ai_tool_policy_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_ai_tool_policy_scope_code UNIQUE (scope_code)
);
COMMENT ON TABLE ai_tool_policy IS '接口授权策略';
COMMENT ON COLUMN ai_tool_policy.scope_code IS '授权范围';
COMMENT ON COLUMN ai_tool_policy.version IS '版本';
COMMENT ON COLUMN ai_tool_policy.grants_json IS '完整授权集';
COMMENT ON COLUMN ai_tool_policy.id IS '主键 ID';
COMMENT ON COLUMN ai_tool_policy.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_tool_policy.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_tool_policy.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_tool_policy.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_tool_policy.deleted IS '是否已删除';


-- ai_model：对话模型
CREATE TABLE ai_model (
	provider_id BIGINT NOT NULL, 
	remote_name VARCHAR2(128 CHAR) NOT NULL, 
	remote_hash VARCHAR2(64 CHAR) NOT NULL, 
	name VARCHAR2(64 CHAR) NOT NULL, 
	context_tokens INTEGER NOT NULL, 
	output_tokens INTEGER NOT NULL, 
	status SMALLINT NOT NULL, 
	version INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_model_provider FOREIGN KEY(provider_id) REFERENCES ai_provider (id), 
	CONSTRAINT ck_ai_model_context_tokens CHECK (context_tokens BETWEEN 4096 AND 2097152), 
	CONSTRAINT ck_ai_model_output_tokens CHECK (output_tokens BETWEEN 64 AND 8192 AND output_tokens < context_tokens), 
	CONSTRAINT ck_ai_model_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_ai_model_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE UNIQUE INDEX uq_ai_model_provider_id ON ai_model (provider_id, remote_hash, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE ai_model IS '对话模型';
COMMENT ON COLUMN ai_model.provider_id IS '供应商编号';
COMMENT ON COLUMN ai_model.remote_name IS '远端模型名';
COMMENT ON COLUMN ai_model.remote_hash IS '远端模型名摘要';
COMMENT ON COLUMN ai_model.name IS '模型名称';
COMMENT ON COLUMN ai_model.context_tokens IS '上下文长度';
COMMENT ON COLUMN ai_model.output_tokens IS '输出上限';
COMMENT ON COLUMN ai_model.status IS '启用状态';
COMMENT ON COLUMN ai_model.version IS '版本';
COMMENT ON COLUMN ai_model.active_key IS '有效标记';
COMMENT ON COLUMN ai_model.id IS '主键 ID';
COMMENT ON COLUMN ai_model.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_model.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_model.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_model.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_model.deleted IS '是否已删除';


-- ai_conversation：本人对话
CREATE TABLE ai_conversation (
	user_id BIGINT NOT NULL, 
	model_id BIGINT NOT NULL, 
	request_id VARCHAR2(32 CHAR) NOT NULL, 
	current_request_id VARCHAR2(32 CHAR), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_conversation_model FOREIGN KEY(model_id) REFERENCES ai_model (id), 
	CONSTRAINT uq_ai_conversation_user_id UNIQUE (user_id, request_id)
);
CREATE INDEX ix_ai_conversation_user_id ON ai_conversation (user_id, update_time, id);
COMMENT ON TABLE ai_conversation IS '本人对话';
COMMENT ON COLUMN ai_conversation.user_id IS '员工编号';
COMMENT ON COLUMN ai_conversation.model_id IS '模型编号';
COMMENT ON COLUMN ai_conversation.request_id IS '创建请求标识';
COMMENT ON COLUMN ai_conversation.current_request_id IS '最新轮次标识';
COMMENT ON COLUMN ai_conversation.id IS '主键 ID';
COMMENT ON COLUMN ai_conversation.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_conversation.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_conversation.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_conversation.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_conversation.deleted IS '是否已删除';


-- ai_message：对话消息
CREATE TABLE ai_message (
	conversation_id BIGINT NOT NULL, 
	user_id BIGINT NOT NULL, 
	request_id VARCHAR2(32 CHAR) NOT NULL, 
	request_hash VARCHAR2(64 CHAR) NOT NULL, 
	role VARCHAR2(12 CHAR) NOT NULL, 
	text TEXT, 
	state VARCHAR2(16 CHAR) NOT NULL, 
	deadline_at DATETIME NOT NULL, 
	auth_revision VARCHAR2(256 CHAR) NOT NULL, 
	error_code INTEGER, 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_message_conversation FOREIGN KEY(conversation_id) REFERENCES ai_conversation (id), 
	CONSTRAINT ck_ai_message_role CHECK (role IN ('user', 'assistant')), 
	CONSTRAINT ck_ai_message_state CHECK (state IN ('running', 'waiting', 'completed', 'failed', 'cancelled', 'unknown')), 
	CONSTRAINT uq_ai_message_conversation_id UNIQUE (conversation_id, request_id, role)
);
CREATE INDEX ix_ai_message_user_id ON ai_message (user_id, conversation_id, id);
COMMENT ON TABLE ai_message IS '对话消息';
COMMENT ON COLUMN ai_message.conversation_id IS '对话编号';
COMMENT ON COLUMN ai_message.user_id IS '员工编号';
COMMENT ON COLUMN ai_message.request_id IS '轮次标识';
COMMENT ON COLUMN ai_message.request_hash IS '请求摘要';
COMMENT ON COLUMN ai_message.role IS '角色';
COMMENT ON COLUMN ai_message.text IS '消息正文';
COMMENT ON COLUMN ai_message.state IS '轮次状态';
COMMENT ON COLUMN ai_message.deadline_at IS '轮次截止时间（UTC）';
COMMENT ON COLUMN ai_message.auth_revision IS '授权版本摘要';
COMMENT ON COLUMN ai_message.error_code IS '错误码';
COMMENT ON COLUMN ai_message.id IS '主键 ID';
COMMENT ON COLUMN ai_message.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_message.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_message.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_message.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_message.deleted IS '是否已删除';


-- ai_usage：模型调用用量
CREATE TABLE ai_usage (
	conversation_id BIGINT NOT NULL, 
	user_id BIGINT NOT NULL, 
	request_id VARCHAR2(32 CHAR) NOT NULL, 
	step INTEGER NOT NULL, 
	provider_id BIGINT NOT NULL, 
	model_id BIGINT NOT NULL, 
	state VARCHAR2(16 CHAR) NOT NULL, 
	meter VARCHAR2(12 CHAR) NOT NULL, 
	input_tokens INTEGER, 
	output_tokens INTEGER, 
	elapsed_ms INTEGER, 
	error_code INTEGER, 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_usage_conversation FOREIGN KEY(conversation_id) REFERENCES ai_conversation (id), 
	CONSTRAINT ck_ai_usage_step CHECK (step BETWEEN 1 AND 12), 
	CONSTRAINT fk_ai_usage_provider FOREIGN KEY(provider_id) REFERENCES ai_provider (id), 
	CONSTRAINT fk_ai_usage_model FOREIGN KEY(model_id) REFERENCES ai_model (id), 
	CONSTRAINT ck_ai_usage_state CHECK (state IN ('started', 'completed', 'failed', 'cancelled', 'unknown')), 
	CONSTRAINT ck_ai_usage_meter CHECK (meter IN ('actual', 'estimated', 'unknown')), 
	CONSTRAINT ck_ai_usage_input_tokens CHECK (input_tokens >= 0), 
	CONSTRAINT ck_ai_usage_output_tokens CHECK (output_tokens >= 0), 
	CONSTRAINT ck_ai_usage_elapsed_ms CHECK (elapsed_ms >= 0), 
	CONSTRAINT ck_ai_usage_counts CHECK ((meter = 'unknown' AND input_tokens IS NULL AND output_tokens IS NULL) OR (meter <> 'unknown' AND input_tokens IS NOT NULL AND output_tokens IS NOT NULL)), 
	CONSTRAINT uq_ai_usage_conversation_id UNIQUE (conversation_id, request_id, step)
);
CREATE INDEX ix_ai_usage_model_id ON ai_usage (model_id, create_time);
CREATE INDEX ix_ai_usage_user_id ON ai_usage (user_id, create_time, id);
COMMENT ON TABLE ai_usage IS '模型调用用量';
COMMENT ON COLUMN ai_usage.conversation_id IS '对话编号';
COMMENT ON COLUMN ai_usage.user_id IS '员工编号';
COMMENT ON COLUMN ai_usage.request_id IS '轮次标识';
COMMENT ON COLUMN ai_usage.step IS '调用序号';
COMMENT ON COLUMN ai_usage.provider_id IS '供应商编号';
COMMENT ON COLUMN ai_usage.model_id IS '模型编号';
COMMENT ON COLUMN ai_usage.state IS '调用状态';
COMMENT ON COLUMN ai_usage.meter IS '计量口径';
COMMENT ON COLUMN ai_usage.input_tokens IS '输入量';
COMMENT ON COLUMN ai_usage.output_tokens IS '输出量';
COMMENT ON COLUMN ai_usage.elapsed_ms IS '耗时（毫秒）';
COMMENT ON COLUMN ai_usage.error_code IS '错误码';
COMMENT ON COLUMN ai_usage.id IS '主键 ID';
COMMENT ON COLUMN ai_usage.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_usage.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_usage.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_usage.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_usage.deleted IS '是否已删除';


-- ai_action：操作提案及回执
CREATE TABLE ai_action (
	message_id BIGINT NOT NULL, 
	user_id BIGINT NOT NULL, 
	family_hash VARCHAR2(64 CHAR) NOT NULL, 
	route_key VARCHAR2(512 CHAR) NOT NULL, 
	definition_hash VARCHAR2(64 CHAR) NOT NULL, 
	policy_version INTEGER NOT NULL, 
	args_cipher TEXT NOT NULL, 
	args_kid VARCHAR2(32 CHAR) NOT NULL, 
	argument_hash VARCHAR2(64 CHAR) NOT NULL, 
	state VARCHAR2(16 CHAR) NOT NULL, 
	expires_at DATETIME NOT NULL, 
	decision VARCHAR2(8 CHAR), 
	decided_at DATETIME, 
	execute_until DATETIME, 
	outcome VARCHAR2(16 CHAR), 
	target_request_id VARCHAR2(32 CHAR), 
	error_message VARCHAR2(255 CHAR), 
	error_code INTEGER, 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_action_message FOREIGN KEY(message_id) REFERENCES ai_message (id), 
	CONSTRAINT ck_ai_action_policy_version CHECK (policy_version BETWEEN 1 AND 2147483647), 
	CONSTRAINT ck_ai_action_state CHECK (state IN ('pending', 'executing', 'rejected', 'expired', 'succeeded', 'not_executed', 'rolled_back', 'failed', 'unknown')), 
	CONSTRAINT ck_ai_action_decision CHECK (decision IN ('approve', 'reject')), 
	CONSTRAINT ck_ai_action_outcome CHECK (outcome IN ('not_executed', 'rolled_back', 'committed', 'failed', 'unknown')), 
	CONSTRAINT uq_ai_action_message_id UNIQUE (message_id)
);
CREATE INDEX ix_ai_action_user_id ON ai_action (user_id, state, expires_at);
COMMENT ON TABLE ai_action IS '操作提案及回执';
COMMENT ON COLUMN ai_action.message_id IS '回复消息编号';
COMMENT ON COLUMN ai_action.user_id IS '员工编号';
COMMENT ON COLUMN ai_action.family_hash IS '登录族摘要';
COMMENT ON COLUMN ai_action.route_key IS '接口键';
COMMENT ON COLUMN ai_action.definition_hash IS '接口定义摘要';
COMMENT ON COLUMN ai_action.policy_version IS '授权策略版本';
COMMENT ON COLUMN ai_action.args_cipher IS '规范命令密文';
COMMENT ON COLUMN ai_action.args_kid IS '密钥版本';
COMMENT ON COLUMN ai_action.argument_hash IS '参数摘要';
COMMENT ON COLUMN ai_action.state IS '操作状态';
COMMENT ON COLUMN ai_action.expires_at IS '确认期限（UTC）';
COMMENT ON COLUMN ai_action.decision IS '本人决定';
COMMENT ON COLUMN ai_action.decided_at IS '决策时间（UTC）';
COMMENT ON COLUMN ai_action.execute_until IS '执行截止时间（UTC）';
COMMENT ON COLUMN ai_action.outcome IS '提交结果';
COMMENT ON COLUMN ai_action.target_request_id IS '目标请求标识';
COMMENT ON COLUMN ai_action.error_message IS '原接口公开业务提示';
COMMENT ON COLUMN ai_action.error_code IS '错误码';
COMMENT ON COLUMN ai_action.id IS '主键 ID';
COMMENT ON COLUMN ai_action.creator IS '创建者账号 ID';
COMMENT ON COLUMN ai_action.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN ai_action.updater IS '更新者账号 ID';
COMMENT ON COLUMN ai_action.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN ai_action.deleted IS '是否已删除';
