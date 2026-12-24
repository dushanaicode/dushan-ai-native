import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint, insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.database_fixtures import owned_tables
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_database.public import BaseDO
from module_product.dal.dataobject.product_brand_do import ProductBrandDO
from module_product.dal.dataobject.product_category_do import ProductCategoryDO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.dataobject.product_property_value_do import ProductPropertyValueDO
from module_product.dal.dataobject.product_sku_do import ProductSkuDO
from module_product.dal.dataobject.product_sku_value_do import ProductSkuValueDO
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.dal.dataobject.product_spu_image_do import ProductSpuImageDO

pytestmark = pytest.mark.unit


def test_shared_models_and_active_keys():
    unique = {
        ProductCategoryDO: {("parent_id", "name", "active_key")},
        ProductBrandDO: {("name", "active_key")},
        ProductPropertyDO: {("name", "active_key")},
        ProductPropertyValueDO: {("property_id", "name", "active_key")},
        ProductSpuDO: set(),
        ProductSkuDO: {("spu_id", "spec_key", "active_key"), ("barcode", "barcode_active_key")},
        ProductSkuValueDO: {("sku_id", "property_id", "active_key")},
        ProductSpuImageDO: {("spu_id", "position", "active_key")},
    }
    registry = DataPermissionRegistry(list(unique))
    checks = set()
    for model, keys in unique.items():
        table = model.__table__
        assert issubclass(model, BaseDO) and registry.require(table).public
        assert table.comment and all(c.comment for c in table.columns)
        assert table.primary_key.columns.keys() == ["id"]
        assert not table.foreign_keys
        assert {
            tuple(c.columns.keys()) for c in table.constraints if isinstance(c, UniqueConstraint)
        } == keys
        checks.update(c.name for c in table.constraints if isinstance(c, CheckConstraint))
    assert len(checks) == 26 and all(name.startswith("ck_pd_") for name in checks)


async def test_sku_checks_and_repeated_barcode_reuse(tmp_path):
    from datetime import datetime

    table = ProductSkuDO.__table__
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'products.db').as_posix()}")
    row = dict(
        spu_id=1,
        spec_key="0",
        price_fen=1,
        reserved_stock=0,
        stock=0,
        barcode="0001",
        create_time=datetime(2026, 1, 1),
        update_time=datetime(2026, 1, 1),
    )
    async with owned_tables(engine, tables=[table]):
        async with engine.begin() as conn:
            for i in (1, 2, 3):
                await conn.execute(insert(table), row | dict(id=i))
                await conn.execute(update(table).where(table.c.id == i).values(deleted=True))
            await conn.execute(insert(table), row | dict(id=4))
            for i in (5, 6):
                await conn.execute(insert(table), row | dict(id=i, spu_id=i, barcode=None))
        for patch in [
            dict(spu_id=2),
            dict(barcode=None),
            dict(spu_id=2, barcode=None, stock=-1),
            dict(spu_id=2, barcode=None, price_fen=0),
            dict(spu_id=2, barcode=None, reserved_stock=-1),
            dict(spu_id=2, barcode=None, reserved_stock=1),
            dict(spu_id=2, barcode=None, price_fen=10_000_000_000),
            dict(spu_id=2, barcode=None, cost_price_fen=-1),
        ]:
            with pytest.raises(IntegrityError):
                async with engine.begin() as conn:
                    await conn.execute(insert(table), row | patch | dict(id=7))
