-- module_product 建表脚本
-- 数据库方言：oceanbase
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。

SET NAMES utf8mb4;

-- product_brand：商品品牌
CREATE TABLE product_brand (
	name VARCHAR(64) NOT NULL COMMENT '名称', 
	logo_url VARCHAR(255) COMMENT '品牌标志地址', 
	sort INTEGER NOT NULL COMMENT '排序', 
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
	CONSTRAINT ck_pd_brand_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_brand_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_brand_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_pd_brand_name UNIQUE (name, active_key)
)COMMENT='商品品牌' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pd_brand_list ON product_brand (status, sort, id);


-- product_category：商品分类
CREATE TABLE product_category (
	parent_id BIGINT NOT NULL COMMENT '父分类编号（一级为0）', 
	name VARCHAR(64) NOT NULL COMMENT '名称', 
	image_url VARCHAR(255) COMMENT '图片地址', 
	sort INTEGER NOT NULL COMMENT '排序', 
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
	CONSTRAINT ck_pd_category_parent_id CHECK (parent_id >= 0), 
	CONSTRAINT ck_pd_category_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_category_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_category_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_pd_category_name UNIQUE (parent_id, name, active_key)
)COMMENT='商品分类' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pd_category_tree ON product_category (parent_id, sort, id);


-- product_property：规格属性
CREATE TABLE product_property (
	name VARCHAR(64) NOT NULL COMMENT '名称', 
	version INTEGER NOT NULL COMMENT '版本', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_property_version CHECK (version BETWEEN 1 AND 2147483647), 
	CONSTRAINT uq_pd_property_name UNIQUE (name, active_key)
)COMMENT='规格属性' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- product_property_value：规格值
CREATE TABLE product_property_value (
	property_id BIGINT NOT NULL COMMENT '属性编号', 
	name VARCHAR(64) NOT NULL COMMENT '名称', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_property_value_property_id CHECK (property_id > 0), 
	CONSTRAINT uq_pd_property_value_name UNIQUE (property_id, name, active_key)
)COMMENT='规格值' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- product_sku：商品规格组合
CREATE TABLE product_sku (
	spu_id BIGINT NOT NULL COMMENT '商品编号', 
	spec_key VARCHAR(120) NOT NULL COMMENT '按属性编号排序的组合键', 
	price_fen BIGINT NOT NULL COMMENT '售价（分）', 
	market_price_fen BIGINT COMMENT '市场价（分）', 
	cost_price_fen BIGINT COMMENT '成本价（分）', 
	stock INTEGER NOT NULL COMMENT '实有量（件）', 
	reserved_stock INTEGER NOT NULL COMMENT '占用量（件）', 
	barcode VARCHAR(64) COMMENT '条码', 
	image_url VARCHAR(255) COMMENT '图片地址', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	barcode_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false AND barcode IS NOT NULL) THEN 1 ELSE NULL END) COMMENT '有效非空条码标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_sku_spu_id CHECK (spu_id > 0), 
	CONSTRAINT ck_pd_sku_price_fen CHECK (price_fen BETWEEN 1 AND 9999999999), 
	CONSTRAINT ck_pd_sku_market_price_fen CHECK (market_price_fen BETWEEN 0 AND 9999999999), 
	CONSTRAINT ck_pd_sku_cost_price_fen CHECK (cost_price_fen BETWEEN 0 AND 9999999999), 
	CONSTRAINT ck_pd_sku_stock CHECK (stock BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_sku_reserved CHECK (reserved_stock BETWEEN 0 AND stock), 
	CONSTRAINT uq_pd_sku_spec UNIQUE (spu_id, spec_key, active_key), 
	CONSTRAINT uq_pd_sku_barcode UNIQUE (barcode, barcode_active_key)
)COMMENT='商品规格组合' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;


-- product_sku_value：SKU 规格值
CREATE TABLE product_sku_value (
	sku_id BIGINT NOT NULL COMMENT 'SKU编号', 
	property_id BIGINT NOT NULL COMMENT '属性编号', 
	value_id BIGINT NOT NULL COMMENT '规格值编号', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_sku_value_sku_id CHECK (sku_id > 0), 
	CONSTRAINT ck_pd_sku_value_property_id CHECK (property_id > 0), 
	CONSTRAINT ck_pd_sku_value_value_id CHECK (value_id > 0), 
	CONSTRAINT uq_pd_sku_value_spec UNIQUE (sku_id, property_id, active_key)
)COMMENT='SKU 规格值' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pd_sku_value_value ON product_sku_value (value_id, sku_id);


-- product_spu：商品
CREATE TABLE product_spu (
	name VARCHAR(128) NOT NULL COMMENT '名称', 
	category_id BIGINT NOT NULL COMMENT '二级分类编号', 
	brand_id BIGINT COMMENT '品牌编号', 
	fulfillment_type VARCHAR(16) NOT NULL COMMENT '交付方式', 
	description TEXT COMMENT '纯文本描述', 
	sort INTEGER NOT NULL COMMENT '排序', 
	status SMALLINT NOT NULL COMMENT '上架状态', 
	version INTEGER NOT NULL COMMENT '版本', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_spu_category_id CHECK (category_id > 0), 
	CONSTRAINT ck_pd_spu_brand_id CHECK (brand_id > 0), 
	CONSTRAINT ck_pd_spu_fulfillment CHECK (fulfillment_type IN ('MANUAL', 'EXPRESS')), 
	CONSTRAINT ck_pd_spu_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_spu_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_spu_version CHECK (version BETWEEN 1 AND 2147483647)
)COMMENT='商品' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE INDEX ix_pd_spu_brand ON product_spu (brand_id, status, id);
CREATE INDEX ix_pd_spu_category ON product_spu (category_id, status, sort, id);
CREATE INDEX ix_pd_spu_list ON product_spu (status, sort, id);


-- product_spu_image：商品图片
CREATE TABLE product_spu_image (
	spu_id BIGINT NOT NULL COMMENT '商品编号', 
	position SMALLINT NOT NULL COMMENT '图片顺序（0为主图）', 
	image_url VARCHAR(255) NOT NULL COMMENT '图片地址', 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END) COMMENT '有效标记', 
	id BIGINT NOT NULL COMMENT '主键 ID' AUTO_INCREMENT, 
	creator VARCHAR(64) NOT NULL COMMENT '创建者账号 ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间（UTC）', 
	updater VARCHAR(64) NOT NULL COMMENT '更新者账号 ID', 
	update_time DATETIME NOT NULL COMMENT '更新时间（UTC）', 
	deleted BOOL NOT NULL COMMENT '是否已删除', 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_spu_image_spu_id CHECK (spu_id > 0), 
	CONSTRAINT ck_pd_spu_image_position CHECK (position BETWEEN 0 AND 8), 
	CONSTRAINT uq_pd_spu_image_pos UNIQUE (spu_id, position, active_key)
)COMMENT='商品图片' ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;
