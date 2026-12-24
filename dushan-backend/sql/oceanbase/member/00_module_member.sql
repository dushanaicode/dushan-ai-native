-- module_member 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- member_config：会员积分配置表
CREATE TABLE member_config (
	point_trade_deduct_enable BOOL NOT NULL COMMENT '积分抵扣开关' DEFAULT false, 
	point_trade_deduct_unit_price INTEGER NOT NULL COMMENT '1 积分抵扣金额（单位：分）', 
	point_trade_deduct_max_price INTEGER NOT NULL COMMENT '单笔积分抵扣上限（单位：分）', 
	point_trade_give_point INTEGER NOT NULL COMMENT '消费 1 元赠送积分数量', 
	point_expire_type SMALLINT NOT NULL COMMENT '积分过期策略，参见 MemberPointExpireTypeEnum', 
	point_expire_value INTEGER NOT NULL COMMENT '积分过期数值（天数或月数）', 
	deletion_retention_days INTEGER NOT NULL COMMENT '注销后保留天数' DEFAULT 180, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_config_active UNIQUE (active_key)
)COMMENT='会员积分配置表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- member_group：会员分组表
CREATE TABLE member_group (
	name VARCHAR(64) NOT NULL COMMENT '分组名称', 
	remark VARCHAR(255) COMMENT '备注', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_group_name UNIQUE (name, active_key)
)COMMENT='会员分组表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_group_status ON member_group (status);


-- member_level：会员等级表
CREATE TABLE member_level (
	name VARCHAR(64) NOT NULL COMMENT '等级名称', 
	level INTEGER NOT NULL COMMENT '等级序号', 
	experience INTEGER NOT NULL COMMENT '升级所需经验', 
	discount_percent INTEGER NOT NULL COMMENT '享受折扣百分比（0-100）', 
	icon VARCHAR(255) COMMENT '等级图标', 
	background_url VARCHAR(255) COMMENT '等级背景图', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_level_num UNIQUE (level, active_key), 
	CONSTRAINT uq_member_level_name UNIQUE (name, active_key)
)COMMENT='会员等级表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_level_status ON member_level (status);


-- member_profile_index：会员画像指标定义表
CREATE TABLE member_profile_index (
	code VARCHAR(64) NOT NULL COMMENT '指标编码', 
	name VARCHAR(64) NOT NULL COMMENT '指标名称', 
	category VARCHAR(32) NOT NULL COMMENT '指标分类，参见 MemberProfileIndexCategoryEnum', 
	data_type VARCHAR(32) NOT NULL COMMENT '数据类型，参见 MemberProfileIndexDataTypeEnum', 
	source_type VARCHAR(32) NOT NULL COMMENT '数据来源类型', 
	source_config JSON COMMENT '数据来源配置（JSON）', 
	description VARCHAR(255) COMMENT '指标描述', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅有效记录参与业务唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_profile_idx_code UNIQUE (code, active_key)
)COMMENT='会员画像指标定义表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_profile_idx_cat ON member_profile_index (category, status);


-- member_segment：会员动态分群表
CREATE TABLE member_segment (
	name VARCHAR(64) NOT NULL COMMENT '分群名称', 
	description VARCHAR(255) COMMENT '分群描述', 
	rule_expression JSON NOT NULL COMMENT '规则表达式（JSON）', 
	user_count INTEGER NOT NULL COMMENT '分群会员人数', 
	last_calculate_time DATETIME COMMENT '最后计算时间（UTC）', 
	version INTEGER NOT NULL COMMENT '分群版本号', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅有效记录参与业务唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_segment_name UNIQUE (name, active_key)
)COMMENT='会员动态分群表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_segment_status ON member_segment (status);


-- member_sign_in_config：会员签到规则配置表
CREATE TABLE member_sign_in_config (
	day INTEGER NOT NULL COMMENT '连续签到第几天', 
	point INTEGER NOT NULL COMMENT '奖励积分', 
	experience INTEGER NOT NULL COMMENT '奖励经验', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_signin_cfg_day UNIQUE (day, active_key)
)COMMENT='会员签到规则配置表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- member_tag：会员标签表
CREATE TABLE member_tag (
	name VARCHAR(64) NOT NULL COMMENT '标签名称', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_tag_name UNIQUE (name, active_key)
)COMMENT='会员标签表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- member_user：会员用户表
CREATE TABLE member_user (
	username VARCHAR(30) COMMENT '会员用户名', 
	mobile VARCHAR(20) COMMENT '手机号码', 
	email VARCHAR(50) COMMENT '邮箱', 
	password VARCHAR(100) COMMENT '加密后的密码', 
	status SMALLINT NOT NULL COMMENT '开启状态（1-启用，0-禁用）', 
	credential_revision INTEGER NOT NULL COMMENT '凭据版本，改密或账号状态变化时递增', 
	register_ip VARCHAR(50) COMMENT '注册 IP', 
	register_terminal SMALLINT COMMENT '注册终端，参见 TerminalEnum', 
	login_ip VARCHAR(50) COMMENT '最后登录 IP', 
	login_date DATETIME COMMENT '最后登录时间（UTC）', 
	deletion_requested_at DATETIME COMMENT '注销申请时间（UTC）', 
	deletion_completed_at DATETIME COMMENT '注销完成时间（UTC）', 
	nickname VARCHAR(30) COMMENT '会员昵称', 
	avatar VARCHAR(512) COMMENT '会员头像', 
	name VARCHAR(30) COMMENT '真实姓名', 
	sex SMALLINT COMMENT '性别', 
	birthday DATETIME COMMENT '出生日期（UTC）', 
	area_id BIGINT COMMENT '所在地编号', 
	mark VARCHAR(255) COMMENT '会员备注', 
	point INTEGER NOT NULL COMMENT '积分余额', 
	tag_ids JSON NOT NULL COMMENT '会员标签编号列表（JSON 数组）', 
	level_id BIGINT COMMENT '会员等级编号', 
	experience INTEGER NOT NULL COMMENT '会员经验', 
	group_id BIGINT COMMENT '会员分组编号', 
	mobile_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND mobile IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '仅未删除且非空手机号参与唯一约束', 
	email_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND email IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '仅未删除且非空邮箱参与唯一约束', 
	username_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND username IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '仅未删除且非空用户名参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_user_mobile UNIQUE (mobile, mobile_active_key), 
	CONSTRAINT uq_member_user_email UNIQUE (email, email_active_key), 
	CONSTRAINT uq_member_user_username UNIQUE (username, username_active_key)
)COMMENT='会员用户表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_user_group ON member_user (group_id);
CREATE INDEX ix_member_user_level ON member_user (level_id);
CREATE INDEX ix_member_user_status ON member_user (status, create_time);


-- member_address：会员收件地址表
CREATE TABLE member_address (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	name VARCHAR(32) NOT NULL COMMENT '收件人名称', 
	mobile VARCHAR(32) NOT NULL COMMENT '手机号', 
	area_id BIGINT NOT NULL COMMENT '地区编号', 
	detail_address VARCHAR(256) NOT NULL COMMENT '收件详细地址', 
	default_status BOOL NOT NULL COMMENT '是否默认地址' DEFAULT false, 
	default_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND default_status = true) THEN 1 ELSE NULL END) COMMENT '仅未删除默认地址参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_address_default UNIQUE (user_id, default_active_key), 
	CONSTRAINT fk_member_address_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员收件地址表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_address_user ON member_address (user_id, default_status);


-- member_experience_record：会员经验记录表
CREATE TABLE member_experience_record (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	biz_type SMALLINT NOT NULL COMMENT '业务类型，参见 MemberExperienceBizTypeEnum', 
	biz_id VARCHAR(64) NOT NULL COMMENT '业务编号', 
	title VARCHAR(128) NOT NULL COMMENT '标题', 
	description VARCHAR(512) NOT NULL COMMENT '描述', 
	experience INTEGER NOT NULL COMMENT '变动经验', 
	total_experience INTEGER NOT NULL COMMENT '变更后的总经验', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_exp_rec_biz UNIQUE (user_id, biz_type, biz_id, active_key), 
	CONSTRAINT fk_member_exp_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员经验记录表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_exp_rec_biz ON member_experience_record (biz_type, biz_id);
CREATE INDEX ix_member_exp_rec_user ON member_experience_record (user_id, create_time);


-- member_identity：会员身份凭证表
CREATE TABLE member_identity (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	identity_type SMALLINT NOT NULL COMMENT '身份凭证类型，参见 MemberIdentityTypeEnum', 
	identifier VARCHAR(128) NOT NULL COMMENT '身份唯一标识', 
	verified BOOL NOT NULL COMMENT '是否已验证' DEFAULT false, 
	verified_time DATETIME COMMENT '验证时间（UTC）', 
	extra JSON COMMENT '扩展信息', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_identity_key UNIQUE (identity_type, identifier, active_key), 
	CONSTRAINT fk_member_identity_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员身份凭证表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_identity_user ON member_identity (user_id);


-- member_level_record：会员等级记录表
CREATE TABLE member_level_record (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	level_id BIGINT COMMENT '等级编号，取消等级时为空', 
	level INTEGER NOT NULL COMMENT '会员等级序号', 
	discount_percent INTEGER NOT NULL COMMENT '享受折扣百分比', 
	experience INTEGER NOT NULL COMMENT '本次变动或目标等级经验', 
	user_experience INTEGER NOT NULL COMMENT '变更后会员总经验', 
	remark VARCHAR(255) COMMENT '备注原因', 
	description VARCHAR(255) NOT NULL COMMENT '变更描述', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT fk_member_level_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员等级记录表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_level_rec_level ON member_level_record (level_id);
CREATE INDEX ix_member_level_rec_user ON member_level_record (user_id, create_time);


-- member_point_account：会员积分账户表
CREATE TABLE member_point_account (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	balance INTEGER NOT NULL COMMENT '可用积分余额', 
	total_earned INTEGER NOT NULL COMMENT '累计获得积分', 
	total_used INTEGER NOT NULL COMMENT '累计使用积分', 
	total_expired INTEGER NOT NULL COMMENT '累计过期积分', 
	frozen INTEGER NOT NULL COMMENT '当前冻结积分', 
	version INTEGER NOT NULL COMMENT '乐观锁版本号', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_point_acct_user UNIQUE (user_id, active_key), 
	CONSTRAINT fk_member_point_acct_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员积分账户表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- member_point_record：会员积分记录表
CREATE TABLE member_point_record (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	biz_id VARCHAR(64) NOT NULL COMMENT '业务编码', 
	biz_type SMALLINT NOT NULL COMMENT '业务类型，参见 MemberPointBizTypeEnum', 
	action SMALLINT NOT NULL COMMENT '积分动作，参见 MemberPointActionEnum', 
	title VARCHAR(128) NOT NULL COMMENT '积分标题', 
	description VARCHAR(512) COMMENT '积分描述', 
	point INTEGER NOT NULL COMMENT '变动积分', 
	total_point INTEGER NOT NULL COMMENT '变动后的积分余额', 
	expire_time DATETIME COMMENT '过期时间（UTC），为空表示永不过期', 
	remaining_point INTEGER NOT NULL COMMENT '剩余可用积分（用于 FIFO 扣减与过期清理）', 
	frozen_point INTEGER NOT NULL COMMENT '当前冻结积分（保留原批次过期时间，用于解冻核销）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	balance_op_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND action BETWEEN 1 AND 2) THEN 1 ELSE NULL END) COMMENT '仅未删除的获取与扣减记录参与同键防反向唯一约束', 
	admin_biz_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND biz_type = 2) THEN 1 ELSE NULL END) COMMENT '仅未删除的管理员调账记录参与操作键全局唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_point_rec_biz UNIQUE (user_id, biz_type, biz_id, action, active_key), 
	CONSTRAINT uq_member_point_rec_balance_op UNIQUE (user_id, biz_type, biz_id, balance_op_active_key), 
	CONSTRAINT uq_member_point_rec_admin_biz UNIQUE (biz_id, admin_biz_active_key), 
	CONSTRAINT fk_member_point_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员积分记录表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_point_rec_expire ON member_point_record (expire_time, remaining_point);
CREATE INDEX ix_member_point_rec_frozen ON member_point_record (user_id, action, frozen_point);
CREATE INDEX ix_member_point_rec_user ON member_point_record (user_id, create_time);


-- member_sign_in_record：会员签到记录表
CREATE TABLE member_sign_in_record (
	user_id BIGINT NOT NULL COMMENT '会员用户编号', 
	day INTEGER NOT NULL COMMENT '连续第几天签到', 
	point INTEGER NOT NULL COMMENT '签到获得积分', 
	experience INTEGER NOT NULL COMMENT '签到获得经验', 
	sign_date DATE NOT NULL COMMENT '签到日期（按框架日期工具本地时区日历日）', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '仅未删除记录参与唯一约束', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_member_signin_rec_date UNIQUE (user_id, sign_date, active_key), 
	CONSTRAINT fk_member_signin_rec_user FOREIGN KEY(user_id) REFERENCES member_user (id)
)COMMENT='会员签到记录表' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_member_signin_rec_user ON member_sign_in_record (user_id, create_time);
