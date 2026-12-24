-- module_member 建表脚本
-- 数据库方言：opengauss
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- member_config：会员积分配置表
CREATE TABLE member_config (
	point_trade_deduct_enable BOOLEAN DEFAULT false NOT NULL, 
	point_trade_deduct_unit_price INTEGER NOT NULL, 
	point_trade_deduct_max_price INTEGER NOT NULL, 
	point_trade_give_point INTEGER NOT NULL, 
	point_expire_type SMALLINT NOT NULL, 
	point_expire_value INTEGER NOT NULL, 
	deletion_retention_days INTEGER DEFAULT 180 NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_config_active UNIQUE (active_key)
);
COMMENT ON TABLE member_config IS '会员积分配置表';
COMMENT ON COLUMN member_config.point_trade_deduct_enable IS '积分抵扣开关';
COMMENT ON COLUMN member_config.point_trade_deduct_unit_price IS '1 积分抵扣金额（单位：分）';
COMMENT ON COLUMN member_config.point_trade_deduct_max_price IS '单笔积分抵扣上限（单位：分）';
COMMENT ON COLUMN member_config.point_trade_give_point IS '消费 1 元赠送积分数量';
COMMENT ON COLUMN member_config.point_expire_type IS '积分过期策略，参见 MemberPointExpireTypeEnum';
COMMENT ON COLUMN member_config.point_expire_value IS '积分过期数值（天数或月数）';
COMMENT ON COLUMN member_config.deletion_retention_days IS '注销后保留天数';
COMMENT ON COLUMN member_config.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_config.id IS '主键 ID';
COMMENT ON COLUMN member_config.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_config.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_config.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_config.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_config.deleted IS '是否已删除';


-- member_group：会员分组表
CREATE TABLE member_group (
	name VARCHAR(64) NOT NULL, 
	remark VARCHAR(255), 
	status SMALLINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_group_name UNIQUE (name, active_key)
);
CREATE INDEX ix_member_group_status ON member_group (status);
COMMENT ON TABLE member_group IS '会员分组表';
COMMENT ON COLUMN member_group.name IS '分组名称';
COMMENT ON COLUMN member_group.remark IS '备注';
COMMENT ON COLUMN member_group.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_group.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_group.id IS '主键 ID';
COMMENT ON COLUMN member_group.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_group.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_group.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_group.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_group.deleted IS '是否已删除';


-- member_level：会员等级表
CREATE TABLE member_level (
	name VARCHAR(64) NOT NULL, 
	level INTEGER NOT NULL, 
	experience INTEGER NOT NULL, 
	discount_percent INTEGER NOT NULL, 
	icon VARCHAR(255), 
	background_url VARCHAR(255), 
	status SMALLINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_level_num UNIQUE (level, active_key), 
	CONSTRAINT uq_member_level_name UNIQUE (name, active_key)
);
CREATE INDEX ix_member_level_status ON member_level (status);
COMMENT ON TABLE member_level IS '会员等级表';
COMMENT ON COLUMN member_level.name IS '等级名称';
COMMENT ON COLUMN member_level.level IS '等级序号';
COMMENT ON COLUMN member_level.experience IS '升级所需经验';
COMMENT ON COLUMN member_level.discount_percent IS '享受折扣百分比（0-100）';
COMMENT ON COLUMN member_level.icon IS '等级图标';
COMMENT ON COLUMN member_level.background_url IS '等级背景图';
COMMENT ON COLUMN member_level.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_level.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_level.id IS '主键 ID';
COMMENT ON COLUMN member_level.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_level.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_level.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_level.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_level.deleted IS '是否已删除';


-- member_profile_index：会员画像指标定义表
CREATE TABLE member_profile_index (
	code VARCHAR(64) NOT NULL, 
	name VARCHAR(64) NOT NULL, 
	category VARCHAR(32) NOT NULL, 
	data_type VARCHAR(32) NOT NULL, 
	source_type VARCHAR(32) NOT NULL, 
	source_config JSON, 
	description VARCHAR(255), 
	status SMALLINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_profile_idx_code UNIQUE (code, active_key)
);
CREATE INDEX ix_member_profile_idx_cat ON member_profile_index (category, status);
COMMENT ON TABLE member_profile_index IS '会员画像指标定义表';
COMMENT ON COLUMN member_profile_index.code IS '指标编码';
COMMENT ON COLUMN member_profile_index.name IS '指标名称';
COMMENT ON COLUMN member_profile_index.category IS '指标分类，参见 MemberProfileIndexCategoryEnum';
COMMENT ON COLUMN member_profile_index.data_type IS '数据类型，参见 MemberProfileIndexDataTypeEnum';
COMMENT ON COLUMN member_profile_index.source_type IS '数据来源类型';
COMMENT ON COLUMN member_profile_index.source_config IS '数据来源配置（JSON）';
COMMENT ON COLUMN member_profile_index.description IS '指标描述';
COMMENT ON COLUMN member_profile_index.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_profile_index.active_key IS '仅有效记录参与业务唯一约束';
COMMENT ON COLUMN member_profile_index.id IS '主键 ID';
COMMENT ON COLUMN member_profile_index.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_profile_index.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_profile_index.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_profile_index.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_profile_index.deleted IS '是否已删除';


-- member_segment：会员动态分群表
CREATE TABLE member_segment (
	name VARCHAR(64) NOT NULL, 
	description VARCHAR(255), 
	rule_expression JSON NOT NULL, 
	user_count INTEGER NOT NULL, 
	last_calculate_time TIMESTAMP WITHOUT TIME ZONE, 
	version INTEGER NOT NULL, 
	status SMALLINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_segment_name UNIQUE (name, active_key)
);
CREATE INDEX ix_member_segment_status ON member_segment (status);
COMMENT ON TABLE member_segment IS '会员动态分群表';
COMMENT ON COLUMN member_segment.name IS '分群名称';
COMMENT ON COLUMN member_segment.description IS '分群描述';
COMMENT ON COLUMN member_segment.rule_expression IS '规则表达式（JSON）';
COMMENT ON COLUMN member_segment.user_count IS '分群会员人数';
COMMENT ON COLUMN member_segment.last_calculate_time IS '最后计算时间（UTC）';
COMMENT ON COLUMN member_segment.version IS '分群版本号';
COMMENT ON COLUMN member_segment.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_segment.active_key IS '仅有效记录参与业务唯一约束';
COMMENT ON COLUMN member_segment.id IS '主键 ID';
COMMENT ON COLUMN member_segment.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_segment.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_segment.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_segment.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_segment.deleted IS '是否已删除';


-- member_sign_in_config：会员签到规则配置表
CREATE TABLE member_sign_in_config (
	day INTEGER NOT NULL, 
	point INTEGER NOT NULL, 
	experience INTEGER NOT NULL, 
	status SMALLINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_signin_cfg_day UNIQUE (day, active_key)
);
COMMENT ON TABLE member_sign_in_config IS '会员签到规则配置表';
COMMENT ON COLUMN member_sign_in_config.day IS '连续签到第几天';
COMMENT ON COLUMN member_sign_in_config.point IS '奖励积分';
COMMENT ON COLUMN member_sign_in_config.experience IS '奖励经验';
COMMENT ON COLUMN member_sign_in_config.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_sign_in_config.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_sign_in_config.id IS '主键 ID';
COMMENT ON COLUMN member_sign_in_config.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_sign_in_config.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_sign_in_config.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_sign_in_config.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_sign_in_config.deleted IS '是否已删除';


-- member_tag：会员标签表
CREATE TABLE member_tag (
	name VARCHAR(64) NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_tag_name UNIQUE (name, active_key)
);
COMMENT ON TABLE member_tag IS '会员标签表';
COMMENT ON COLUMN member_tag.name IS '标签名称';
COMMENT ON COLUMN member_tag.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_tag.id IS '主键 ID';
COMMENT ON COLUMN member_tag.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_tag.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_tag.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_tag.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_tag.deleted IS '是否已删除';


-- member_user：会员用户表
CREATE TABLE member_user (
	username VARCHAR(30), 
	mobile VARCHAR(20), 
	email VARCHAR(50), 
	password VARCHAR(100), 
	status SMALLINT NOT NULL, 
	credential_revision INTEGER NOT NULL, 
	register_ip VARCHAR(50), 
	register_terminal SMALLINT, 
	login_ip VARCHAR(50), 
	login_date TIMESTAMP WITHOUT TIME ZONE, 
	deletion_requested_at TIMESTAMP WITHOUT TIME ZONE, 
	deletion_completed_at TIMESTAMP WITHOUT TIME ZONE, 
	nickname VARCHAR(30), 
	avatar VARCHAR(512), 
	name VARCHAR(30), 
	sex SMALLINT, 
	birthday TIMESTAMP WITHOUT TIME ZONE, 
	area_id BIGINT, 
	mark VARCHAR(255), 
	point INTEGER NOT NULL, 
	tag_ids JSON NOT NULL, 
	level_id BIGINT, 
	experience INTEGER NOT NULL, 
	group_id BIGINT, 
	mobile_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND mobile IS NOT NULL) THEN 1 ELSE NULL END) STORED, 
	email_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND email IS NOT NULL) THEN 1 ELSE NULL END) STORED, 
	username_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND username IS NOT NULL) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_user_mobile UNIQUE (mobile, mobile_active_key), 
	CONSTRAINT uq_member_user_email UNIQUE (email, email_active_key), 
	CONSTRAINT uq_member_user_username UNIQUE (username, username_active_key)
);
CREATE INDEX ix_member_user_group ON member_user (group_id);
CREATE INDEX ix_member_user_level ON member_user (level_id);
CREATE INDEX ix_member_user_status ON member_user (status, create_time);
COMMENT ON TABLE member_user IS '会员用户表';
COMMENT ON COLUMN member_user.username IS '会员用户名';
COMMENT ON COLUMN member_user.mobile IS '手机号码';
COMMENT ON COLUMN member_user.email IS '邮箱';
COMMENT ON COLUMN member_user.password IS '加密后的密码';
COMMENT ON COLUMN member_user.status IS '开启状态（1-启用，0-禁用）';
COMMENT ON COLUMN member_user.credential_revision IS '凭据版本，改密或账号状态变化时递增';
COMMENT ON COLUMN member_user.register_ip IS '注册 IP';
COMMENT ON COLUMN member_user.register_terminal IS '注册终端，参见 TerminalEnum';
COMMENT ON COLUMN member_user.login_ip IS '最后登录 IP';
COMMENT ON COLUMN member_user.login_date IS '最后登录时间（UTC）';
COMMENT ON COLUMN member_user.deletion_requested_at IS '注销申请时间（UTC）';
COMMENT ON COLUMN member_user.deletion_completed_at IS '注销完成时间（UTC）';
COMMENT ON COLUMN member_user.nickname IS '会员昵称';
COMMENT ON COLUMN member_user.avatar IS '会员头像';
COMMENT ON COLUMN member_user.name IS '真实姓名';
COMMENT ON COLUMN member_user.sex IS '性别';
COMMENT ON COLUMN member_user.birthday IS '出生日期（UTC）';
COMMENT ON COLUMN member_user.area_id IS '所在地编号';
COMMENT ON COLUMN member_user.mark IS '会员备注';
COMMENT ON COLUMN member_user.point IS '积分余额';
COMMENT ON COLUMN member_user.tag_ids IS '会员标签编号列表（JSON 数组）';
COMMENT ON COLUMN member_user.level_id IS '会员等级编号';
COMMENT ON COLUMN member_user.experience IS '会员经验';
COMMENT ON COLUMN member_user.group_id IS '会员分组编号';
COMMENT ON COLUMN member_user.mobile_active_key IS '仅未删除且非空手机号参与唯一约束';
COMMENT ON COLUMN member_user.email_active_key IS '仅未删除且非空邮箱参与唯一约束';
COMMENT ON COLUMN member_user.username_active_key IS '仅未删除且非空用户名参与唯一约束';
COMMENT ON COLUMN member_user.id IS '主键 ID';
COMMENT ON COLUMN member_user.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_user.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_user.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_user.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_user.deleted IS '是否已删除';


-- member_address：会员收件地址表
CREATE TABLE member_address (
	user_id BIGINT NOT NULL, 
	name VARCHAR(32) NOT NULL, 
	mobile VARCHAR(32) NOT NULL, 
	area_id BIGINT NOT NULL, 
	detail_address VARCHAR(256) NOT NULL, 
	default_status BOOLEAN DEFAULT false NOT NULL, 
	default_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND default_status = true) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_address_default UNIQUE (user_id, default_active_key), 
	CONSTRAINT fk_member_address_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_address_user ON member_address (user_id, default_status);
COMMENT ON TABLE member_address IS '会员收件地址表';
COMMENT ON COLUMN member_address.user_id IS '会员用户编号';
COMMENT ON COLUMN member_address.name IS '收件人名称';
COMMENT ON COLUMN member_address.mobile IS '手机号';
COMMENT ON COLUMN member_address.area_id IS '地区编号';
COMMENT ON COLUMN member_address.detail_address IS '收件详细地址';
COMMENT ON COLUMN member_address.default_status IS '是否默认地址';
COMMENT ON COLUMN member_address.default_active_key IS '仅未删除默认地址参与唯一约束';
COMMENT ON COLUMN member_address.id IS '主键 ID';
COMMENT ON COLUMN member_address.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_address.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_address.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_address.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_address.deleted IS '是否已删除';


-- member_experience_record：会员经验记录表
CREATE TABLE member_experience_record (
	user_id BIGINT NOT NULL, 
	biz_type SMALLINT NOT NULL, 
	biz_id VARCHAR(64) NOT NULL, 
	title VARCHAR(128) NOT NULL, 
	description VARCHAR(512) NOT NULL, 
	experience INTEGER NOT NULL, 
	total_experience INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_exp_rec_biz UNIQUE (user_id, biz_type, biz_id, active_key), 
	CONSTRAINT fk_member_exp_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_exp_rec_biz ON member_experience_record (biz_type, biz_id);
CREATE INDEX ix_member_exp_rec_user ON member_experience_record (user_id, create_time);
COMMENT ON TABLE member_experience_record IS '会员经验记录表';
COMMENT ON COLUMN member_experience_record.user_id IS '会员用户编号';
COMMENT ON COLUMN member_experience_record.biz_type IS '业务类型，参见 MemberExperienceBizTypeEnum';
COMMENT ON COLUMN member_experience_record.biz_id IS '业务编号';
COMMENT ON COLUMN member_experience_record.title IS '标题';
COMMENT ON COLUMN member_experience_record.description IS '描述';
COMMENT ON COLUMN member_experience_record.experience IS '变动经验';
COMMENT ON COLUMN member_experience_record.total_experience IS '变更后的总经验';
COMMENT ON COLUMN member_experience_record.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_experience_record.id IS '主键 ID';
COMMENT ON COLUMN member_experience_record.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_experience_record.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_experience_record.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_experience_record.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_experience_record.deleted IS '是否已删除';


-- member_identity：会员身份凭证表
CREATE TABLE member_identity (
	user_id BIGINT NOT NULL, 
	identity_type SMALLINT NOT NULL, 
	identifier VARCHAR(128) NOT NULL, 
	verified BOOLEAN DEFAULT false NOT NULL, 
	verified_time TIMESTAMP WITHOUT TIME ZONE, 
	extra JSON, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_identity_key UNIQUE (identity_type, identifier, active_key), 
	CONSTRAINT fk_member_identity_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_identity_user ON member_identity (user_id);
COMMENT ON TABLE member_identity IS '会员身份凭证表';
COMMENT ON COLUMN member_identity.user_id IS '会员用户编号';
COMMENT ON COLUMN member_identity.identity_type IS '身份凭证类型，参见 MemberIdentityTypeEnum';
COMMENT ON COLUMN member_identity.identifier IS '身份唯一标识';
COMMENT ON COLUMN member_identity.verified IS '是否已验证';
COMMENT ON COLUMN member_identity.verified_time IS '验证时间（UTC）';
COMMENT ON COLUMN member_identity.extra IS '扩展信息';
COMMENT ON COLUMN member_identity.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_identity.id IS '主键 ID';
COMMENT ON COLUMN member_identity.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_identity.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_identity.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_identity.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_identity.deleted IS '是否已删除';


-- member_level_record：会员等级记录表
CREATE TABLE member_level_record (
	user_id BIGINT NOT NULL, 
	level_id BIGINT, 
	level INTEGER NOT NULL, 
	discount_percent INTEGER NOT NULL, 
	experience INTEGER NOT NULL, 
	user_experience INTEGER NOT NULL, 
	remark VARCHAR(255), 
	description VARCHAR(255) NOT NULL, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_member_level_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_level_rec_level ON member_level_record (level_id);
CREATE INDEX ix_member_level_rec_user ON member_level_record (user_id, create_time);
COMMENT ON TABLE member_level_record IS '会员等级记录表';
COMMENT ON COLUMN member_level_record.user_id IS '会员用户编号';
COMMENT ON COLUMN member_level_record.level_id IS '等级编号，取消等级时为空';
COMMENT ON COLUMN member_level_record.level IS '会员等级序号';
COMMENT ON COLUMN member_level_record.discount_percent IS '享受折扣百分比';
COMMENT ON COLUMN member_level_record.experience IS '本次变动或目标等级经验';
COMMENT ON COLUMN member_level_record.user_experience IS '变更后会员总经验';
COMMENT ON COLUMN member_level_record.remark IS '备注原因';
COMMENT ON COLUMN member_level_record.description IS '变更描述';
COMMENT ON COLUMN member_level_record.id IS '主键 ID';
COMMENT ON COLUMN member_level_record.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_level_record.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_level_record.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_level_record.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_level_record.deleted IS '是否已删除';


-- member_point_account：会员积分账户表
CREATE TABLE member_point_account (
	user_id BIGINT NOT NULL, 
	balance INTEGER NOT NULL, 
	total_earned INTEGER NOT NULL, 
	total_used INTEGER NOT NULL, 
	total_expired INTEGER NOT NULL, 
	frozen INTEGER NOT NULL, 
	version INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_point_acct_user UNIQUE (user_id, active_key), 
	CONSTRAINT fk_member_point_acct_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
COMMENT ON TABLE member_point_account IS '会员积分账户表';
COMMENT ON COLUMN member_point_account.user_id IS '会员用户编号';
COMMENT ON COLUMN member_point_account.balance IS '可用积分余额';
COMMENT ON COLUMN member_point_account.total_earned IS '累计获得积分';
COMMENT ON COLUMN member_point_account.total_used IS '累计使用积分';
COMMENT ON COLUMN member_point_account.total_expired IS '累计过期积分';
COMMENT ON COLUMN member_point_account.frozen IS '当前冻结积分';
COMMENT ON COLUMN member_point_account.version IS '乐观锁版本号';
COMMENT ON COLUMN member_point_account.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_point_account.id IS '主键 ID';
COMMENT ON COLUMN member_point_account.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_point_account.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_point_account.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_point_account.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_point_account.deleted IS '是否已删除';


-- member_point_record：会员积分记录表
CREATE TABLE member_point_record (
	user_id BIGINT NOT NULL, 
	biz_id VARCHAR(64) NOT NULL, 
	biz_type SMALLINT NOT NULL, 
	action SMALLINT NOT NULL, 
	title VARCHAR(128) NOT NULL, 
	description VARCHAR(512), 
	point INTEGER NOT NULL, 
	total_point INTEGER NOT NULL, 
	expire_time TIMESTAMP WITHOUT TIME ZONE, 
	remaining_point INTEGER NOT NULL, 
	frozen_point INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	balance_op_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND action BETWEEN 1 AND 2) THEN 1 ELSE NULL END) STORED, 
	admin_biz_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND biz_type = 2) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_point_rec_biz UNIQUE (user_id, biz_type, biz_id, action, active_key), 
	CONSTRAINT uq_member_point_rec_balance_op UNIQUE (user_id, biz_type, biz_id, balance_op_active_key), 
	CONSTRAINT uq_member_point_rec_admin_biz UNIQUE (biz_id, admin_biz_active_key), 
	CONSTRAINT fk_member_point_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_point_rec_expire ON member_point_record (expire_time, remaining_point);
CREATE INDEX ix_member_point_rec_frozen ON member_point_record (user_id, action, frozen_point);
CREATE INDEX ix_member_point_rec_user ON member_point_record (user_id, create_time);
COMMENT ON TABLE member_point_record IS '会员积分记录表';
COMMENT ON COLUMN member_point_record.user_id IS '会员用户编号';
COMMENT ON COLUMN member_point_record.biz_id IS '业务编码';
COMMENT ON COLUMN member_point_record.biz_type IS '业务类型，参见 MemberPointBizTypeEnum';
COMMENT ON COLUMN member_point_record.action IS '积分动作，参见 MemberPointActionEnum';
COMMENT ON COLUMN member_point_record.title IS '积分标题';
COMMENT ON COLUMN member_point_record.description IS '积分描述';
COMMENT ON COLUMN member_point_record.point IS '变动积分';
COMMENT ON COLUMN member_point_record.total_point IS '变动后的积分余额';
COMMENT ON COLUMN member_point_record.expire_time IS '过期时间（UTC），为空表示永不过期';
COMMENT ON COLUMN member_point_record.remaining_point IS '剩余可用积分（用于 FIFO 扣减与过期清理）';
COMMENT ON COLUMN member_point_record.frozen_point IS '当前冻结积分（保留原批次过期时间，用于解冻核销）';
COMMENT ON COLUMN member_point_record.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_point_record.balance_op_active_key IS '仅未删除的获取与扣减记录参与同键防反向唯一约束';
COMMENT ON COLUMN member_point_record.admin_biz_active_key IS '仅未删除的管理员调账记录参与操作键全局唯一约束';
COMMENT ON COLUMN member_point_record.id IS '主键 ID';
COMMENT ON COLUMN member_point_record.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_point_record.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_point_record.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_point_record.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_point_record.deleted IS '是否已删除';


-- member_sign_in_record：会员签到记录表
CREATE TABLE member_sign_in_record (
	user_id BIGINT NOT NULL, 
	day INTEGER NOT NULL, 
	point INTEGER NOT NULL, 
	experience INTEGER NOT NULL, 
	sign_date DATE NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) STORED, 
	id BIGSERIAL NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	create_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updater VARCHAR(64) NOT NULL, 
	update_time TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_signin_rec_date UNIQUE (user_id, sign_date, active_key), 
	CONSTRAINT fk_member_signin_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
);
CREATE INDEX ix_member_signin_rec_user ON member_sign_in_record (user_id, create_time);
COMMENT ON TABLE member_sign_in_record IS '会员签到记录表';
COMMENT ON COLUMN member_sign_in_record.user_id IS '会员用户编号';
COMMENT ON COLUMN member_sign_in_record.day IS '连续第几天签到';
COMMENT ON COLUMN member_sign_in_record.point IS '签到获得积分';
COMMENT ON COLUMN member_sign_in_record.experience IS '签到获得经验';
COMMENT ON COLUMN member_sign_in_record.sign_date IS '签到日期（按框架日期工具本地时区日历日）';
COMMENT ON COLUMN member_sign_in_record.active_key IS '仅未删除记录参与唯一约束';
COMMENT ON COLUMN member_sign_in_record.id IS '主键 ID';
COMMENT ON COLUMN member_sign_in_record.creator IS '创建者账号 ID';
COMMENT ON COLUMN member_sign_in_record.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN member_sign_in_record.updater IS '更新者账号 ID';
COMMENT ON COLUMN member_sign_in_record.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN member_sign_in_record.deleted IS '是否已删除';
