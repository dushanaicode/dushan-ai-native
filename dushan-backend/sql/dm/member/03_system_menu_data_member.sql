-- 由 mysql/member/03_system_menu_data_member.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200001, '会员管理', '', 103000000, 0, '/member', 'ep:avatar', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200101, '会员列表', '', 103010000, 10000000200001, 'user', 'ep:user', 'member/user/index', 'MemberUser', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200102, '会员查询', 'member:user:query', 103010001, 10000000200101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200103, '会员修改', 'member:user:update', 103010002, 10000000200101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200104, '调整等级', 'member:user:update-level', 103010003, 10000000200101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200105, '调整积分', 'member:user:update-point', 103010004, 10000000200101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200201, '会员分组', '', 103020000, 10000000200001, 'group', 'ep:collection', 'member/group/index', 'MemberGroup', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200202, '分组查询', 'member:group:query', 103020001, 10000000200201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200203, '分组新增', 'member:group:create', 103020002, 10000000200201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200204, '分组修改', 'member:group:update', 103020003, 10000000200201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200205, '分组删除', 'member:group:delete', 103020004, 10000000200201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200301, '会员标签', '', 103030000, 10000000200001, 'tag', 'ep:price-tag', 'member/tag/index', 'MemberTag', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200302, '标签查询', 'member:tag:query', 103030001, 10000000200301, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200303, '标签新增', 'member:tag:create', 103030002, 10000000200301, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200304, '标签修改', 'member:tag:update', 103030003, 10000000200301, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200305, '标签删除', 'member:tag:delete', 103030004, 10000000200301, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200401, '会员等级', '', 103040000, 10000000200001, 'level', 'ep:medal', 'member/level/index', 'MemberLevel', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200402, '等级查询', 'member:level:query', 103040001, 10000000200401, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200403, '等级新增', 'member:level:create', 103040002, 10000000200401, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200404, '等级修改', 'member:level:update', 103040003, 10000000200401, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200405, '等级删除', 'member:level:delete', 103040004, 10000000200401, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200501, '等级记录', '', 103050000, 10000000200001, 'level-record', 'ep:tickets', 'member/level-record/index', 'MemberLevelRecord', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200502, '等级记录查询', 'member:level-record:query', 103050001, 10000000200501, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200601, '经验记录', '', 103060000, 10000000200001, 'experience-record', 'ep:trend-charts', 'member/experience-record/index', 'MemberExperienceRecord', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200602, '经验记录查询', 'member:experience-record:query', 103060001, 10000000200601, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200701, '会员设置', '', 103070000, 10000000200001, 'config', 'ep:setting', 'member/config/index', 'MemberConfig', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200702, '设置查询', 'member:config:query', 103070001, 10000000200701, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200703, '设置保存', 'member:config:save', 103070002, 10000000200701, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200801, '积分记录', '', 103080000, 10000000200001, 'point-record', 'ep:coin', 'member/point-record/index', 'MemberPointRecord', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200802, '积分记录查询', 'member:point-record:query', 103080001, 10000000200801, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200901, '签到规则', '', 103090000, 10000000200001, 'sign-in-config', 'ep:calendar', 'member/sign-in-config/index', 'MemberSignInConfig', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200902, '签到规则查询', 'member:sign-in-config:query', 103090001, 10000000200901, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200903, '签到规则新增', 'member:sign-in-config:create', 103090002, 10000000200901, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200904, '签到规则修改', 'member:sign-in-config:update', 103090003, 10000000200901, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000200905, '签到规则删除', 'member:sign-in-config:delete', 103090004, 10000000200901, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201001, '签到记录', '', 103100000, 10000000200001, 'sign-in-record', 'ep:checked', 'member/sign-in-record/index', 'MemberSignInRecord', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201002, '签到记录查询', 'member:sign-in-record:query', 103100001, 10000000201001, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201101, '画像指标', '', 103110000, 10000000200001, 'profile-index', 'ep:data-analysis', 'member/profile-index/index', 'MemberProfileIndex', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201102, '指标查询', 'member:profile-index:query', 103110001, 10000000201101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201103, '指标新增', 'member:profile-index:create', 103110002, 10000000201101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201104, '指标修改', 'member:profile-index:update', 103110003, 10000000201101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201105, '指标删除', 'member:profile-index:delete', 103110004, 10000000201101, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201201, '会员分群', '', 103120000, 10000000200001, 'segment', 'ep:pie-chart', 'member/segment/index', 'MemberSegment', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201202, '分群查询', 'member:segment:query', 103120001, 10000000201201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201203, '分群新增', 'member:segment:create', 103120002, 10000000201201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201204, '分群修改', 'member:segment:update', 103120003, 10000000201201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000201205, '分群删除', 'member:segment:delete', 103120004, 10000000201201, '', '', '', '', 1, 1, 1, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;
