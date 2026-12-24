-- module_ai 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- ai_provider：模型供应商
CREATE TABLE ai_provider (
	code VARCHAR(32) NOT NULL COMMENT '编码', 
	name VARCHAR(64) NOT NULL COMMENT '供应商名称', 
	protocol VARCHAR(32) NOT NULL COMMENT '协议', 
	base_url VARCHAR(255) NOT NULL COMMENT '规范地址', 
	key_cipher TEXT NOT NULL COMMENT '凭据密文', 
	key_kid VARCHAR(32) NOT NULL COMMENT '密钥版本', 
	status SMALLINT NOT NULL COMMENT '启用状态', 
	version INTEGER NOT NULL COMMENT '版本', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_ai_provider_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_ai_provider_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_ai_provider_code UNIQUE (code, active_key)
)COMMENT='模型供应商' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- ai_tool_policy：接口授权策略
CREATE TABLE ai_tool_policy (
	scope_code VARCHAR(16) NOT NULL COMMENT '授权范围', 
	version INTEGER NOT NULL COMMENT '版本', 
	grants_json LONGTEXT NOT NULL COMMENT '完整授权集', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_ai_tool_policy_scope_code CHECK (scope_code = 'admin'), 
	CONSTRAINT ck_ai_tool_policy_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_ai_tool_policy_scope_code UNIQUE (scope_code)
)COMMENT='接口授权策略' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- ai_model：对话模型
CREATE TABLE ai_model (
	provider_id BIGINT NOT NULL COMMENT '供应商编号', 
	remote_name VARCHAR(128) NOT NULL COMMENT '远端模型名', 
	remote_hash VARCHAR(64) NOT NULL COMMENT '远端模型名摘要', 
	name VARCHAR(64) NOT NULL COMMENT '模型名称', 
	context_tokens INTEGER NOT NULL COMMENT '上下文长度', 
	output_tokens INTEGER NOT NULL COMMENT '输出上限', 
	status SMALLINT NOT NULL COMMENT '启用状态', 
	version INTEGER NOT NULL COMMENT '版本', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_model_provider FOREIGN KEY(provider_id) REFERENCES ai_provider (id), 
	CONSTRAINT ck_ai_model_context_tokens CHECK (context_tokens BETWEEN 4096 AND 2097152), 
	CONSTRAINT ck_ai_model_output_tokens CHECK (output_tokens BETWEEN 64 AND 8192 AND output_tokens < context_tokens), 
	CONSTRAINT ck_ai_model_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_ai_model_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_ai_model_provider_id UNIQUE (provider_id, remote_hash, active_key)
)COMMENT='对话模型' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- ai_conversation：本人对话
CREATE TABLE ai_conversation (
	user_id BIGINT NOT NULL COMMENT '员工编号', 
	model_id BIGINT NOT NULL COMMENT '模型编号', 
	request_id VARCHAR(32) NOT NULL COMMENT '创建请求标识', 
	current_request_id VARCHAR(32) COMMENT '最新轮次标识', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_conversation_model FOREIGN KEY(model_id) REFERENCES ai_model (id), 
	CONSTRAINT uq_ai_conversation_user_id UNIQUE (user_id, request_id)
)COMMENT='本人对话' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_ai_conversation_user_id ON ai_conversation (user_id, update_time, id);


-- ai_message：对话消息
CREATE TABLE ai_message (
	conversation_id BIGINT NOT NULL COMMENT '对话编号', 
	user_id BIGINT NOT NULL COMMENT '员工编号', 
	request_id VARCHAR(32) NOT NULL COMMENT '轮次标识', 
	request_hash VARCHAR(64) NOT NULL COMMENT '请求摘要', 
	`role` VARCHAR(12) COLLATE utf8mb4_bin NOT NULL COMMENT '角色', 
	text LONGTEXT COMMENT '消息正文', 
	state VARCHAR(16) COLLATE utf8mb4_bin NOT NULL COMMENT '轮次状态', 
	deadline_at DATETIME NOT NULL COMMENT '轮次截止时间（UTC）', 
	auth_revision VARCHAR(256) NOT NULL COMMENT '授权版本摘要', 
	error_code INTEGER COMMENT '错误码', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_message_conversation FOREIGN KEY(conversation_id) REFERENCES ai_conversation (id), 
	CONSTRAINT ck_ai_message_role CHECK (role IN ('user', 'assistant')), 
	CONSTRAINT ck_ai_message_state CHECK (state IN ('running', 'waiting', 'completed', 'failed', 'cancelled', 'unknown')), 
	CONSTRAINT uq_ai_message_conversation_id UNIQUE (conversation_id, request_id, `role`)
)COMMENT='对话消息' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_ai_message_user_id ON ai_message (user_id, conversation_id, id);


-- ai_usage：模型调用用量
CREATE TABLE ai_usage (
	conversation_id BIGINT NOT NULL COMMENT '对话编号', 
	user_id BIGINT NOT NULL COMMENT '员工编号', 
	request_id VARCHAR(32) NOT NULL COMMENT '轮次标识', 
	step INTEGER NOT NULL COMMENT '调用序号', 
	provider_id BIGINT NOT NULL COMMENT '供应商编号', 
	model_id BIGINT NOT NULL COMMENT '模型编号', 
	state VARCHAR(16) COLLATE utf8mb4_bin NOT NULL COMMENT '调用状态', 
	meter VARCHAR(12) COLLATE utf8mb4_bin NOT NULL COMMENT '计量口径', 
	input_tokens INTEGER COMMENT '输入量', 
	output_tokens INTEGER COMMENT '输出量', 
	elapsed_ms INTEGER COMMENT '耗时（毫秒）', 
	error_code INTEGER COMMENT '错误码', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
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
)COMMENT='模型调用用量' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_ai_usage_model_id ON ai_usage (model_id, create_time);
CREATE INDEX ix_ai_usage_user_id ON ai_usage (user_id, create_time, id);


-- ai_action：操作提案及回执
CREATE TABLE ai_action (
	message_id BIGINT NOT NULL COMMENT '回复消息编号', 
	user_id BIGINT NOT NULL COMMENT '员工编号', 
	family_hash VARCHAR(64) NOT NULL COMMENT '登录族摘要', 
	route_key VARCHAR(512) NOT NULL COMMENT '接口键', 
	definition_hash VARCHAR(64) NOT NULL COMMENT '接口定义摘要', 
	policy_version INTEGER NOT NULL COMMENT '授权策略版本', 
	args_cipher LONGTEXT NOT NULL COMMENT '规范命令密文', 
	args_kid VARCHAR(32) NOT NULL COMMENT '密钥版本', 
	argument_hash VARCHAR(64) NOT NULL COMMENT '参数摘要', 
	state VARCHAR(16) COLLATE utf8mb4_bin NOT NULL COMMENT '操作状态', 
	expires_at DATETIME NOT NULL COMMENT '确认期限（UTC）', 
	decision VARCHAR(8) COLLATE utf8mb4_bin COMMENT '本人决定', 
	decided_at DATETIME COMMENT '决策时间（UTC）', 
	execute_until DATETIME COMMENT '执行截止时间（UTC）', 
	outcome VARCHAR(16) COLLATE utf8mb4_bin COMMENT '提交结果', 
	target_request_id VARCHAR(32) COMMENT '目标请求标识', 
	error_message VARCHAR(255) COMMENT '原接口公开业务提示', 
	error_code INTEGER COMMENT '错误码', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_ai_action_message FOREIGN KEY(message_id) REFERENCES ai_message (id), 
	CONSTRAINT ck_ai_action_policy_version CHECK (policy_version BETWEEN 1 AND 2147483647), 
	CONSTRAINT ck_ai_action_state CHECK (state IN ('pending', 'executing', 'rejected', 'expired', 'succeeded', 'not_executed', 'rolled_back', 'failed', 'unknown')), 
	CONSTRAINT ck_ai_action_decision CHECK (decision IN ('approve', 'reject')), 
	CONSTRAINT ck_ai_action_outcome CHECK (outcome IN ('not_executed', 'rolled_back', 'committed', 'failed', 'unknown')), 
	CONSTRAINT uq_ai_action_message_id UNIQUE (message_id)
)COMMENT='操作提案及回执' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_ai_action_user_id ON ai_action (user_id, state, expires_at);
