-- 由 mysql/product/03_system_menu_data_product.sql 生成；请修改 MySQL 源文件后重新生成。

-- 仅用于空库首次初始化，不支持重复执行。

SET IDENTITY_INSERT system_menu ON;

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600001, '商品中心', '', 107000000, 0, '/product', 'ep:goods', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'group', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600101, '商品分类', '', 107010000, 10000000600001, 'category', 'ep:folder', 'product/category/index', 'ProductCategory', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600102, '查询', 'product:category:query', 107010001, 10000000600101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600103, '新增', 'product:category:create', 107010002, 10000000600101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600104, '编辑', 'product:category:update', 107010003, 10000000600101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600105, '删除', 'product:category:delete', 107010004, 10000000600101, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600201, '品牌', '', 107020000, 10000000600001, 'brand', 'ep:collection-tag', 'product/brand/index', 'ProductBrand', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600202, '查询', 'product:brand:query', 107020001, 10000000600201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600203, '新增', 'product:brand:create', 107020002, 10000000600201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600204, '编辑', 'product:brand:update', 107020003, 10000000600201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600205, '删除', 'product:brand:delete', 107020004, 10000000600201, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600301, '规格属性', '', 107030000, 10000000600001, 'property', 'ep:grid', 'product/property/index', 'ProductProperty', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600302, '查询', 'product:property:query', 107030001, 10000000600301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600303, '新增', 'product:property:create', 107030002, 10000000600301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600304, '编辑', 'product:property:update', 107030003, 10000000600301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600305, '删除', 'product:property:delete', 107030004, 10000000600301, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600401, '商品列表', '', 107040000, 10000000600001, 'spu', 'ep:goods', 'product/spu/index', 'ProductSpu', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'page', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600402, '查询', 'product:spu:query', 107040001, 10000000600401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600403, '新增', 'product:spu:create', 107040002, 10000000600401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600404, '编辑', 'product:spu:update', 107040003, 10000000600401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600405, '删除', 'product:spu:delete', 107040004, 10000000600401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

INSERT INTO system_menu (id, name, permission, sort, parent_id, path, icon, component, component_name, status, visible, keep_alive, always_show, creator, create_time, updater, update_time, deleted, kind, data_permission, url) VALUES
(10000000600406, '上下架', 'product:spu:update-status', 107040005, 10000000600401, '', '', '', '', 1, 1, 0, 0, 'system', GETUTCDATE(), 'system', GETUTCDATE(), 0, 'action', 0, NULL);

SET IDENTITY_INSERT system_menu OFF;
