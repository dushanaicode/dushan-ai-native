-- 由 mysql/member/02_system_dict_data_member.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_dict_type ON;

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010301, '会员经验业务类型', 'member_experience_biz_type', 1, '会员 - 经验业务类型', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010302, '会员积分业务类型', 'member_point_biz_type', 1, '会员 - 积分业务类型', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010303, '积分流水动作', 'member_point_action', 1, '会员 - 积分流水动作', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010304, '积分过期策略', 'member_point_expire_type', 1, '会员 - 积分过期策略', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010305, '会员登录凭证类型', 'member_identity_type', 1, '会员 - 登录凭证类型', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010306, '画像指标分类', 'member_profile_index_category', 1, '会员 - 画像指标分类', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010307, '画像指标数据类型', 'member_profile_index_data_type', 1, '会员 - 画像指标数据类型', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_type (id, name, type, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000010308, '终端类型', 'terminal', 1, '通用 - 客户端终端类型', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_type OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020301, 1, '管理员调整', '0', 'member_experience_biz_type', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020302, 2, '邀新奖励', '1', 'member_experience_biz_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020303, 3, '签到奖励', '4', 'member_experience_biz_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020304, 4, '抽奖奖励', '5', 'member_experience_biz_type', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020305, 5, '下单奖励', '11', 'member_experience_biz_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020306, 6, '下单退款', '12', 'member_experience_biz_type', 1, 'danger', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020307, 1, '签到', '1', 'member_point_biz_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020308, 2, '管理员修改', '2', 'member_point_biz_type', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020309, 3, '订单积分抵扣', '11', 'member_point_biz_type', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020310, 4, '订单积分抵扣退还', '12', 'member_point_biz_type', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020311, 5, '订单积分奖励', '13', 'member_point_biz_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020312, 6, '订单积分奖励退还', '14', 'member_point_biz_type', 1, 'danger', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020313, 7, '积分过期', '21', 'member_point_biz_type', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020314, 1, '获取', '1', 'member_point_action', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020315, 2, '扣减', '2', 'member_point_action', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020316, 3, '过期', '3', 'member_point_action', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020317, 4, '冻结', '4', 'member_point_action', 1, 'danger', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020318, 5, '解冻', '5', 'member_point_action', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020319, 1, '永不过期', '0', 'member_point_expire_type', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020320, 2, '固定天数', '1', 'member_point_expire_type', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020321, 3, '固定月数', '2', 'member_point_expire_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020322, 4, '年底清零', '3', 'member_point_expire_type', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020323, 1, '手机号', '1', 'member_identity_type', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020324, 2, '邮箱', '2', 'member_identity_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020325, 3, '用户名', '3', 'member_identity_type', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020326, 4, '微信', '4', 'member_identity_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020327, 5, '社交三方', '5', 'member_identity_type', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020328, 1, '基础属性', 'basic', 'member_profile_index_category', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020329, 2, '行为指标', 'behavior', 'member_profile_index_category', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020330, 3, '资产指标', 'asset', 'member_profile_index_category', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020331, 4, '自定义指标', 'custom', 'member_profile_index_category', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020332, 1, '文本', 'string', 'member_profile_index_data_type', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020333, 2, '数值', 'number', 'member_profile_index_data_type', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020334, 3, '布尔', 'boolean', 'member_profile_index_data_type', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020335, 4, '日期', 'date', 'member_profile_index_data_type', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020336, 5, '数组', 'array', 'member_profile_index_data_type', 1, 'danger', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;

SET IDENTITY_INSERT system_dict_data ON;

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020337, 1, '未知', '0', 'terminal', 1, 'info', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020338, 2, '微信小程序', '10', 'terminal', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020339, 3, '微信公众号', '11', 'terminal', 1, 'success', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020340, 4, 'H5 网页', '20', 'terminal', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020341, 5, '手机 App', '31', 'terminal', 1, 'warning', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dict_data (id, sort, label, "value", dict_type, status, color_type, remark, creator, create_time, updater, update_time, deleted) VALUES
(10200000020342, 6, '桌面端', '40', 'terminal', 1, 'primary', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dict_data OFF;
