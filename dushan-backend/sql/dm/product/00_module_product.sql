-- module_product 建表脚本
-- 数据库方言：dm
-- 本文件由模型导出生成，请勿手工修改；表结构变更请改模型后重新导出。


-- product_brand：商品品牌
CREATE TABLE product_brand (
	name VARCHAR2(64 CHAR) NOT NULL, 
	logo_url VARCHAR2(255 CHAR), 
	sort INTEGER NOT NULL, 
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
	CONSTRAINT ck_pd_brand_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_brand_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_brand_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE UNIQUE INDEX uq_pd_brand_name ON product_brand (name, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
CREATE INDEX ix_pd_brand_list ON product_brand (status, sort, id);
COMMENT ON TABLE product_brand IS '商品品牌';
COMMENT ON COLUMN product_brand.name IS '名称';
COMMENT ON COLUMN product_brand.logo_url IS '品牌标志地址';
COMMENT ON COLUMN product_brand.sort IS '排序';
COMMENT ON COLUMN product_brand.status IS '启用状态';
COMMENT ON COLUMN product_brand.version IS '版本';
COMMENT ON COLUMN product_brand.active_key IS '有效标记';
COMMENT ON COLUMN product_brand.id IS '主键 ID';
COMMENT ON COLUMN product_brand.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_brand.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_brand.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_brand.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_brand.deleted IS '是否已删除';


-- product_category：商品分类
CREATE TABLE product_category (
	parent_id BIGINT NOT NULL, 
	name VARCHAR2(64 CHAR) NOT NULL, 
	image_url VARCHAR2(255 CHAR), 
	sort INTEGER NOT NULL, 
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
	CONSTRAINT ck_pd_category_parent_id CHECK (parent_id >= 0), 
	CONSTRAINT ck_pd_category_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_category_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_category_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE UNIQUE INDEX uq_pd_category_name ON product_category (parent_id, name, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
CREATE INDEX ix_pd_category_tree ON product_category (parent_id, sort, id);
COMMENT ON TABLE product_category IS '商品分类';
COMMENT ON COLUMN product_category.parent_id IS '父分类编号（一级为0）';
COMMENT ON COLUMN product_category.name IS '名称';
COMMENT ON COLUMN product_category.image_url IS '图片地址';
COMMENT ON COLUMN product_category.sort IS '排序';
COMMENT ON COLUMN product_category.status IS '启用状态';
COMMENT ON COLUMN product_category.version IS '版本';
COMMENT ON COLUMN product_category.active_key IS '有效标记';
COMMENT ON COLUMN product_category.id IS '主键 ID';
COMMENT ON COLUMN product_category.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_category.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_category.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_category.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_category.deleted IS '是否已删除';


-- product_property：规格属性
CREATE TABLE product_property (
	name VARCHAR2(64 CHAR) NOT NULL, 
	version INTEGER NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_property_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE UNIQUE INDEX uq_pd_property_name ON product_property (name, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE product_property IS '规格属性';
COMMENT ON COLUMN product_property.name IS '名称';
COMMENT ON COLUMN product_property.version IS '版本';
COMMENT ON COLUMN product_property.active_key IS '有效标记';
COMMENT ON COLUMN product_property.id IS '主键 ID';
COMMENT ON COLUMN product_property.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_property.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_property.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_property.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_property.deleted IS '是否已删除';


-- product_property_value：规格值
CREATE TABLE product_property_value (
	property_id BIGINT NOT NULL, 
	name VARCHAR2(64 CHAR) NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_property_value_property_id CHECK (property_id > 0)
);
CREATE UNIQUE INDEX uq_pd_property_value_name ON product_property_value (property_id, name, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE product_property_value IS '规格值';
COMMENT ON COLUMN product_property_value.property_id IS '属性编号';
COMMENT ON COLUMN product_property_value.name IS '名称';
COMMENT ON COLUMN product_property_value.active_key IS '有效标记';
COMMENT ON COLUMN product_property_value.id IS '主键 ID';
COMMENT ON COLUMN product_property_value.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_property_value.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_property_value.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_property_value.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_property_value.deleted IS '是否已删除';


-- product_sku：商品规格组合
CREATE TABLE product_sku (
	spu_id BIGINT NOT NULL, 
	spec_key VARCHAR2(120 CHAR) NOT NULL, 
	price_fen BIGINT NOT NULL, 
	market_price_fen BIGINT, 
	cost_price_fen BIGINT, 
	stock INTEGER NOT NULL, 
	reserved_stock INTEGER NOT NULL, 
	barcode VARCHAR2(64 CHAR), 
	image_url VARCHAR2(255 CHAR), 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	barcode_active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0 AND barcode IS NOT NULL) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_sku_spu_id CHECK (spu_id > 0), 
	CONSTRAINT ck_pd_sku_price_fen CHECK (price_fen BETWEEN 1 AND 9999999999), 
	CONSTRAINT ck_pd_sku_market_price_fen CHECK (market_price_fen BETWEEN 0 AND 9999999999), 
	CONSTRAINT ck_pd_sku_cost_price_fen CHECK (cost_price_fen BETWEEN 0 AND 9999999999), 
	CONSTRAINT ck_pd_sku_stock CHECK (stock BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_sku_reserved CHECK (reserved_stock BETWEEN 0 AND stock)
);
CREATE UNIQUE INDEX uq_pd_sku_barcode ON product_sku (barcode, barcode_active_key, CASE WHEN barcode IS NOT NULL AND barcode_active_key IS NOT NULL THEN NULL ELSE id END);
CREATE UNIQUE INDEX uq_pd_sku_spec ON product_sku (spu_id, spec_key, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE product_sku IS '商品规格组合';
COMMENT ON COLUMN product_sku.spu_id IS '商品编号';
COMMENT ON COLUMN product_sku.spec_key IS '按属性编号排序的组合键';
COMMENT ON COLUMN product_sku.price_fen IS '售价（分）';
COMMENT ON COLUMN product_sku.market_price_fen IS '市场价（分）';
COMMENT ON COLUMN product_sku.cost_price_fen IS '成本价（分）';
COMMENT ON COLUMN product_sku.stock IS '实有量（件）';
COMMENT ON COLUMN product_sku.reserved_stock IS '占用量（件）';
COMMENT ON COLUMN product_sku.barcode IS '条码';
COMMENT ON COLUMN product_sku.image_url IS '图片地址';
COMMENT ON COLUMN product_sku.active_key IS '有效标记';
COMMENT ON COLUMN product_sku.barcode_active_key IS '有效非空条码标记';
COMMENT ON COLUMN product_sku.id IS '主键 ID';
COMMENT ON COLUMN product_sku.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_sku.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_sku.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_sku.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_sku.deleted IS '是否已删除';


-- product_sku_value：SKU 规格值
CREATE TABLE product_sku_value (
	sku_id BIGINT NOT NULL, 
	property_id BIGINT NOT NULL, 
	value_id BIGINT NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_sku_value_sku_id CHECK (sku_id > 0), 
	CONSTRAINT ck_pd_sku_value_property_id CHECK (property_id > 0), 
	CONSTRAINT ck_pd_sku_value_value_id CHECK (value_id > 0)
);
CREATE UNIQUE INDEX uq_pd_sku_value_spec ON product_sku_value (sku_id, property_id, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
CREATE INDEX ix_pd_sku_value_value ON product_sku_value (value_id, sku_id);
COMMENT ON TABLE product_sku_value IS 'SKU 规格值';
COMMENT ON COLUMN product_sku_value.sku_id IS 'SKU编号';
COMMENT ON COLUMN product_sku_value.property_id IS '属性编号';
COMMENT ON COLUMN product_sku_value.value_id IS '规格值编号';
COMMENT ON COLUMN product_sku_value.active_key IS '有效标记';
COMMENT ON COLUMN product_sku_value.id IS '主键 ID';
COMMENT ON COLUMN product_sku_value.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_sku_value.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_sku_value.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_sku_value.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_sku_value.deleted IS '是否已删除';


-- product_spu：商品
CREATE TABLE product_spu (
	name VARCHAR2(128 CHAR) NOT NULL, 
	category_id BIGINT NOT NULL, 
	brand_id BIGINT, 
	fulfillment_type VARCHAR2(16 CHAR) NOT NULL, 
	description TEXT, 
	sort INTEGER NOT NULL, 
	status SMALLINT NOT NULL, 
	version INTEGER NOT NULL, 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_spu_category_id CHECK (category_id > 0), 
	CONSTRAINT ck_pd_spu_brand_id CHECK (brand_id > 0), 
	CONSTRAINT ck_pd_spu_fulfillment CHECK (fulfillment_type IN ('MANUAL', 'EXPRESS')), 
	CONSTRAINT ck_pd_spu_sort CHECK (sort BETWEEN 0 AND 2147483647), 
	CONSTRAINT ck_pd_spu_status CHECK (status IN (0, 1)), 
	CONSTRAINT ck_pd_spu_version CHECK (version BETWEEN 1 AND 2147483647)
);
CREATE INDEX ix_pd_spu_brand ON product_spu (brand_id, status, id);
CREATE INDEX ix_pd_spu_category ON product_spu (category_id, status, sort, id);
CREATE INDEX ix_pd_spu_list ON product_spu (status, sort, id);
COMMENT ON TABLE product_spu IS '商品';
COMMENT ON COLUMN product_spu.name IS '名称';
COMMENT ON COLUMN product_spu.category_id IS '二级分类编号';
COMMENT ON COLUMN product_spu.brand_id IS '品牌编号';
COMMENT ON COLUMN product_spu.fulfillment_type IS '交付方式';
COMMENT ON COLUMN product_spu.description IS '纯文本描述';
COMMENT ON COLUMN product_spu.sort IS '排序';
COMMENT ON COLUMN product_spu.status IS '上架状态';
COMMENT ON COLUMN product_spu.version IS '版本';
COMMENT ON COLUMN product_spu.id IS '主键 ID';
COMMENT ON COLUMN product_spu.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_spu.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_spu.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_spu.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_spu.deleted IS '是否已删除';


-- product_spu_image：商品图片
CREATE TABLE product_spu_image (
	spu_id BIGINT NOT NULL, 
	position SMALLINT NOT NULL, 
	image_url VARCHAR2(255 CHAR) NOT NULL, 
	active_key SMALLINT GENERATED ALWAYS AS (CASE WHEN (deleted = 0) THEN 1 ELSE NULL END), 
	id BIGINT NOT NULL IDENTITY(1, 1), 
	creator VARCHAR2(64 CHAR) NOT NULL, 
	create_time DATETIME NOT NULL, 
	updater VARCHAR2(64 CHAR) NOT NULL, 
	update_time DATETIME NOT NULL, 
	deleted SMALLINT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_pd_spu_image_spu_id CHECK (spu_id > 0), 
	CONSTRAINT ck_pd_spu_image_position CHECK (position BETWEEN 0 AND 8)
);
CREATE UNIQUE INDEX uq_pd_spu_image_pos ON product_spu_image (spu_id, position, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END);
COMMENT ON TABLE product_spu_image IS '商品图片';
COMMENT ON COLUMN product_spu_image.spu_id IS '商品编号';
COMMENT ON COLUMN product_spu_image.position IS '图片顺序（0为主图）';
COMMENT ON COLUMN product_spu_image.image_url IS '图片地址';
COMMENT ON COLUMN product_spu_image.active_key IS '有效标记';
COMMENT ON COLUMN product_spu_image.id IS '主键 ID';
COMMENT ON COLUMN product_spu_image.creator IS '创建者账号 ID';
COMMENT ON COLUMN product_spu_image.create_time IS '创建时间（UTC）';
COMMENT ON COLUMN product_spu_image.updater IS '更新者账号 ID';
COMMENT ON COLUMN product_spu_image.update_time IS '更新时间（UTC）';
COMMENT ON COLUMN product_spu_image.deleted IS '是否已删除';
