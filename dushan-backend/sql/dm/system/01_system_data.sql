-- 由 mysql/system/01_system_data.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_dept ON;

INSERT INTO system_dept (id, name, parent_id, sort, leader_user_id, phone, email, status, creator, create_time, updater, update_time, deleted) VALUES
(10100000020001, '渡山无界', 0, 1, 10100000010001, '13800000000', 'example@example.com', 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dept (id, name, parent_id, sort, leader_user_id, phone, email, status, creator, create_time, updater, update_time, deleted) VALUES
(10100000020002, '技术部', 10100000020001, 1, NULL, NULL, NULL, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dept (id, name, parent_id, sort, leader_user_id, phone, email, status, creator, create_time, updater, update_time, deleted) VALUES
(10100000020003, '产品部', 10100000020001, 2, NULL, NULL, NULL, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_dept (id, name, parent_id, sort, leader_user_id, phone, email, status, creator, create_time, updater, update_time, deleted) VALUES
(10100000020004, '运营部', 10100000020001, 3, NULL, NULL, NULL, 1, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_dept OFF;

SET IDENTITY_INSERT system_post ON;

INSERT INTO system_post (id, code, name, sort, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000030001, 'CEO', '董事长', 1, 1, NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_post (id, code, name, sort, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000030002, 'CTO', '技术总监', 2, 1, NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_post (id, code, name, sort, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000030003, 'PM', '项目经理', 3, 1, NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_post (id, code, name, sort, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000030004, 'DEV', '开发工程师', 4, 1, NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_post (id, code, name, sort, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000030005, 'OPS', '运维工程师', 5, 1, NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_post OFF;

SET IDENTITY_INSERT system_role ON;

INSERT INTO system_role (id, name, code, sort, data_scope, data_scope_dept_ids, builtin, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000040001, '超级管理员', 'super_admin', 1, 1, '[]', 1, 1, '超级管理员，拥有所有权限', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role (id, name, code, sort, data_scope, data_scope_dept_ids, builtin, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000040002, '普通角色', 'common', 2, 1, '[]', 1, 1, '普通角色，仅查看权限', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role (id, name, code, sort, data_scope, data_scope_dept_ids, builtin, status, remark, creator, create_time, updater, update_time, deleted) VALUES
(10100000040003, '只读演示', 'readonly', 3, 1, '[]', 2, 1, '只读演示，仅查看权限', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_role OFF;

SET IDENTITY_INSERT system_users ON;

INSERT INTO system_users (id, username, password, nickname, remark, dept_id, post_ids, email, mobile, sex, avatar, status, login_ip, login_date, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) VALUES
(10100000010001, 'admin', '!UNINITIALIZED!', '管理员', '超级管理员', 10100000020001, '[10100000030001]', 'example@example.com', '13800000000', 0, NULL, 0, '127.0.0.1', GETUTCDATE(), 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1, 1, 1);

INSERT INTO system_users (id, username, password, nickname, remark, dept_id, post_ids, email, mobile, sex, avatar, status, login_ip, login_date, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) VALUES
(10100000010002, 'dushan', '!UNINITIALIZED!', '渡山', '技术总监', 10100000020002, '[10100000030002]', 'dushan@example.com', '13800138001', 1, NULL, 0, '', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1, 1, 1);

INSERT INTO system_users (id, username, password, nickname, remark, dept_id, post_ids, email, mobile, sex, avatar, status, login_ip, login_date, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) VALUES
(10100000010003, 'jingli', '!UNINITIALIZED!', '渡山经理', '项目经理', 10100000020002, '[10100000030003]', 'jingli@example.com', '13800138002', 1, NULL, 0, '', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1, 1, 1);

INSERT INTO system_users (id, username, password, nickname, remark, dept_id, post_ids, email, mobile, sex, avatar, status, login_ip, login_date, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) VALUES
(10100000010004, 'demo', '!UNINITIALIZED!', '演示用户', '只读演示账号', 10100000020001, '[]', NULL, NULL, 0, NULL, 0, '', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1, 1, 1);

SET IDENTITY_INSERT system_users OFF;

SET IDENTITY_INSERT system_user_profiles ON;

INSERT INTO system_user_profiles (id, user_id, bio, tags, address, skills, work_scope, expertise, communication_style, creator, create_time, updater, update_time, deleted) VALUES
(10100000050001, 10100000010001, '系统超级管理员', '["管理员", "全栈"]', '渡山无界总部', '["Python", "FastAPI", "Vue3"]', '系统架构设计与全局管理', '全栈开发、系统架构', 'technical', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_profiles (id, user_id, bio, tags, address, skills, work_scope, expertise, communication_style, creator, create_time, updater, update_time, deleted) VALUES
(10100000050002, 10100000010002, '技术总监，负责架构设计', '["CTO", "架构师"]', '渡山无界总部', '["Python", "Go", "微服务", "K8s"]', '技术架构设计与团队管理', '微服务架构、云原生', 'technical', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_profiles (id, user_id, bio, tags, address, skills, work_scope, expertise, communication_style, creator, create_time, updater, update_time, deleted) VALUES
(10100000050003, 10100000010003, '项目经理，负责项目交付', '["PM", "敏捷"]', '渡山无界总部', '["项目管理", "Scrum", "JIRA"]', '项目交付与团队协调', '敏捷项目管理', 'formal', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_profiles (id, user_id, bio, tags, address, skills, work_scope, expertise, communication_style, creator, create_time, updater, update_time, deleted) VALUES
(10100000050004, 10100000010004, '只读演示账号，用于查看业务功能', '["演示"]', '渡山无界总部', '[]', '查看系统功能演示', '只读浏览', 'formal', 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_user_profiles OFF;

SET IDENTITY_INSERT system_user_post ON;

INSERT INTO system_user_post (id, user_id, post_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000060001, 10100000010001, 10100000030001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_post (id, user_id, post_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000060002, 10100000010002, 10100000030002, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_post (id, user_id, post_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000060003, 10100000010003, 10100000030003, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_user_post OFF;

SET IDENTITY_INSERT system_user_role ON;

INSERT INTO system_user_role (id, user_id, role_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000070001, 10100000010001, 10100000040001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_role (id, user_id, role_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000070002, 10100000010002, 10100000040002, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_role (id, user_id, role_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000070003, 10100000010003, 10100000040002, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_user_role (id, user_id, role_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000070004, 10100000010004, 10100000040003, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_user_role OFF;

SET IDENTITY_INSERT system_role_menu ON;

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075001, 10100000040002, 10000000000001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075002, 10100000040002, 10000000000101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075003, 10100000040002, 10000000000102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075004, 10100000040002, 10000000000201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075005, 10100000040002, 10000000000202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075008, 10100000040002, 10000000000401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075009, 10100000040002, 10000000000402, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075010, 10100000040002, 10000000000501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075011, 10100000040002, 10000000000502, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075014, 10100000040002, 10000000000701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075015, 10100000040002, 10000000000711, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075016, 10100000040002, 10000000000712, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075017, 10100000040002, 10000000000721, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075018, 10100000040002, 10000000000722, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075019, 10100000040002, 10000000000732, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075020, 10100000040002, 10000000000741, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075021, 10100000040002, 10000000000742, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075022, 10100000040002, 10000000000801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075030, 10100000040002, 10000000001101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075031, 10100000040002, 10000000001111, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075032, 10100000040002, 10000000001112, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075033, 10100000040002, 10000000001121, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075034, 10100000040002, 10000000001122, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075040, 10100000040002, 10000000001401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075043, 10100000040002, 10000000001421, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075044, 10100000040002, 10000000001422, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075045, 10100000040002, 10000000001501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075046, 10100000040002, 10000000001511, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075047, 10100000040002, 10000000001512, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075048, 10100000040002, 10000000001521, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075049, 10100000040002, 10000000001522, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075050, 10100000040002, 10000000001601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075051, 10100000040002, 10000000001602, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075052, 10100000040002, 10000000001701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075053, 10100000040002, 10000000001702, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075054, 10100000040002, 10000000001801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075055, 10100000040002, 10000000001802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075056, 10100000040002, 10000000002001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075057, 10100000040002, 10000000100001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075060, 10100000040002, 10000000100201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075061, 10100000040002, 10000000100211, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075062, 10100000040002, 10000000100212, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075063, 10100000040002, 10000000100221, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075064, 10100000040002, 10000000100222, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075065, 10100000040002, 10000000100301, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075071, 10100000040002, 10000000100601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075072, 10100000040002, 10000000100611, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075073, 10100000040002, 10000000100612, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075074, 10100000040002, 10000000100621, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075075, 10100000040002, 10000000100622, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075076, 10100000040002, 10000000100701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075082, 10100000040002, 10000000100741, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075083, 10100000040002, 10000000100742, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075084, 10100000040002, 10000000100801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075085, 10100000040002, 10000000100802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075089, 10100000040002, 10000000101001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075090, 10100000040002, 10000000101101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075091, 10100000040002, 10000000101201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075092, 10100000040003, 10000000000001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075093, 10100000040003, 10000000000101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075094, 10100000040003, 10000000000102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075095, 10100000040003, 10000000000201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075096, 10100000040003, 10000000000202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075099, 10100000040003, 10000000000401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075100, 10100000040003, 10000000000402, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075101, 10100000040003, 10000000000501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075102, 10100000040003, 10000000000502, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075105, 10100000040003, 10000000000701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075106, 10100000040003, 10000000000711, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075107, 10100000040003, 10000000000712, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075108, 10100000040003, 10000000000721, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075109, 10100000040003, 10000000000722, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075110, 10100000040003, 10000000000732, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075111, 10100000040003, 10000000000741, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075112, 10100000040003, 10000000000742, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075113, 10100000040003, 10000000000801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075121, 10100000040003, 10000000001101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075122, 10100000040003, 10000000001111, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075123, 10100000040003, 10000000001112, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075124, 10100000040003, 10000000001121, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075125, 10100000040003, 10000000001122, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075131, 10100000040003, 10000000001401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075134, 10100000040003, 10000000001421, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075135, 10100000040003, 10000000001422, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075136, 10100000040003, 10000000001501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075137, 10100000040003, 10000000001511, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075138, 10100000040003, 10000000001512, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075139, 10100000040003, 10000000001521, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075140, 10100000040003, 10000000001522, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075141, 10100000040003, 10000000001601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075142, 10100000040003, 10000000001602, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075143, 10100000040003, 10000000001701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075144, 10100000040003, 10000000001702, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075145, 10100000040003, 10000000001801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075146, 10100000040003, 10000000001802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075147, 10100000040003, 10000000002001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075148, 10100000040003, 10000000100001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075151, 10100000040003, 10000000100201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075152, 10100000040003, 10000000100211, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075153, 10100000040003, 10000000100212, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075154, 10100000040003, 10000000100221, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075155, 10100000040003, 10000000100222, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075156, 10100000040003, 10000000100301, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075162, 10100000040003, 10000000100601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075163, 10100000040003, 10000000100611, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075164, 10100000040003, 10000000100612, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075165, 10100000040003, 10000000100621, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075166, 10100000040003, 10000000100622, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075167, 10100000040003, 10000000100701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075173, 10100000040003, 10000000100741, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075174, 10100000040003, 10000000100742, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075175, 10100000040003, 10000000100801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075176, 10100000040003, 10000000100802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075180, 10100000040003, 10000000101001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075181, 10100000040003, 10000000101101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075182, 10100000040003, 10000000101201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075183, 10100000040002, 10000000100312, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075184, 10100000040003, 10000000100312, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075201, 10100000040002, 10000000200001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075202, 10100000040002, 10000000200101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075203, 10100000040002, 10000000200102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075204, 10100000040002, 10000000200201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075205, 10100000040002, 10000000200202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075206, 10100000040002, 10000000200301, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075207, 10100000040002, 10000000200302, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075208, 10100000040002, 10000000200401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075209, 10100000040002, 10000000200402, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075210, 10100000040002, 10000000200501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075211, 10100000040002, 10000000200502, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075212, 10100000040002, 10000000200601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075213, 10100000040002, 10000000200602, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075214, 10100000040002, 10000000200701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075215, 10100000040002, 10000000200702, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075216, 10100000040002, 10000000200801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075217, 10100000040002, 10000000200802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075218, 10100000040002, 10000000200901, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075219, 10100000040002, 10000000200902, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075220, 10100000040002, 10000000201001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075221, 10100000040002, 10000000201002, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075222, 10100000040002, 10000000201101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075223, 10100000040002, 10000000201102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075224, 10100000040002, 10000000201201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075225, 10100000040002, 10000000201202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075226, 10100000040003, 10000000200001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075227, 10100000040003, 10000000200101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075228, 10100000040003, 10000000200102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075229, 10100000040003, 10000000200201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075230, 10100000040003, 10000000200202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075231, 10100000040003, 10000000200301, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075232, 10100000040003, 10000000200302, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075233, 10100000040003, 10000000200401, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075234, 10100000040003, 10000000200402, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075235, 10100000040003, 10000000200501, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075236, 10100000040003, 10000000200502, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075237, 10100000040003, 10000000200601, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075238, 10100000040003, 10000000200602, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075239, 10100000040003, 10000000200701, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075240, 10100000040003, 10000000200702, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075241, 10100000040003, 10000000200801, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075242, 10100000040003, 10000000200802, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075243, 10100000040003, 10000000200901, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075244, 10100000040003, 10000000200902, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075245, 10100000040003, 10000000201001, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075246, 10100000040003, 10000000201002, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075247, 10100000040003, 10000000201101, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075248, 10100000040003, 10000000201102, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075249, 10100000040003, 10000000201201, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

INSERT INTO system_role_menu (id, role_id, menu_id, creator, create_time, updater, update_time, deleted) VALUES
(10100000075250, 10100000040003, 10000000201202, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0);

SET IDENTITY_INSERT system_role_menu OFF;

SET IDENTITY_INSERT system_oauth2_client ON;

INSERT INTO system_oauth2_client (id, client_id, secret, name, logo, description, status, user_type, access_token_validity_seconds, refresh_token_validity_seconds, redirect_uris, authorized_grant_types, scopes, auto_approve_scopes, authorities, resource_ids, additional_information, creator, create_time, updater, update_time, deleted, credential_revision) VALUES
(10100000080001, 'default', '!UNINITIALIZED!', '渡山管理后台', 'https://localhost/favicon.ico', '默认管理后台客户端', 0, 2, 1800, 2592000, '["http://localhost"]', '["password", "authorization_code", "refresh_token", "implicit"]', '["user.read", "user.write"]', '["user.read"]', '[]', '[]', NULL, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 1);

SET IDENTITY_INSERT system_oauth2_client OFF;

SET IDENTITY_INSERT system_notification_notice ON;

INSERT INTO system_notification_notice (id, code, title, content, type, user_type, channels, sms_template_code, mail_account_id, publisher, status, builtin, creator, create_time, updater, update_time, deleted) VALUES
(10100000100001, 'system_announcement_publish', '公告', '<p>这是一个公告。</p>', 1, 2, '["INTERNAL"]', 'system-notice', 10100000085001, '渡山', 1, 1, '10100000010001', '2026-02-14 10:56:36', '10100000010001', '2026-02-14 12:48:24', 0);

SET IDENTITY_INSERT system_notification_notice OFF;

SET IDENTITY_INSERT system_authorization_revision ON;

INSERT INTO system_authorization_revision (id, revision, creator, updater, create_time, update_time, deleted) VALUES
(1, 1, '', '', GETUTCDATE(), GETUTCDATE(), 0);

SET IDENTITY_INSERT system_authorization_revision OFF;
