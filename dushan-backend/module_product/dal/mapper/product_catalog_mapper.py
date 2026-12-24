from __future__ import annotations

from sqlalchemy import BigInteger, cast, func, or_, select
from sqlalchemy.orm import aliased

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper, ManagedAsyncSession
from framework.starter_di.public import mapper
from module_product.controller.admin.vo.spec_resp_vo import SpecRespVO
from module_product.controller.admin.vo.spu_page_req_vo import SpuPageReqVO
from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO
from module_product.dal.dataobject.product_brand_do import ProductBrandDO
from module_product.dal.dataobject.product_category_do import ProductCategoryDO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.dataobject.product_property_value_do import ProductPropertyValueDO
from module_product.dal.dataobject.product_sku_do import ProductSkuDO
from module_product.dal.dataobject.product_sku_value_do import ProductSkuValueDO
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.dal.dataobject.product_spu_image_do import ProductSpuImageDO
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_product.definitions.enums.product_status_enum import ProductStatusEnum
from module_product.service.bo.product_summary_bo import ProductSummaryBO


@mapper()
class ProductCatalogMapper(BaseMapper[ProductSpuDO]):
    def __init__(self) -> None:
        super().__init__(ProductSpuDO)

    @staticmethod
    def _selection(public: bool):
        spu = ProductSpuDO
        category = ProductCategoryDO
        brand = ProductBrandDO
        statement = (
            select(spu.id)
            .join(category, category.id == spu.category_id)
            .outerjoin(brand, brand.id == spu.brand_id)
        )
        if public:
            parent = aliased(category)
            enabled = StatusEnum.ENABLE.code
            statement = statement.join(parent, parent.id == category.parent_id).where(
                spu.status == ProductStatusEnum.ON_SALE,
                category.status == enabled,
                parent.status == enabled,
                parent.parent_id == 0,
                or_(spu.brand_id.is_(None), brand.status == enabled),
                spu.fulfillment_type.in_(("MANUAL", "EXPRESS")),
                select(ProductSkuDO.id)
                .where(
                    ProductSkuDO.spu_id == spu.id,
                    ProductSkuDO.price_fen > 0,
                    ProductSkuDO.stock > ProductSkuDO.reserved_stock,
                )
                .exists(),
                select(ProductSpuImageDO.id)
                .where(ProductSpuImageDO.spu_id == spu.id, ProductSpuImageDO.position == 0)
                .exists(),
            )
        return statement

    async def page(self, req: PublicSpuPageReqVO, *, public: bool) -> PageResult[ProductSummaryBO]:
        spu = ProductSpuDO
        statement = self._selection(public)
        if req.category_id is not None:
            statement = statement.where(
                or_(
                    spu.category_id == req.category_id,
                    ProductCategoryDO.parent_id == req.category_id,
                )
            )
        if req.brand_id is not None:
            statement = statement.where(spu.brand_id == req.brand_id)
        if req.keyword is not None:
            statement = statement.where(
                spu.name.icontains(req.keyword, autoescape=True, escape="!")
            )
        if isinstance(req, SpuPageReqVO) and req.status is not None:
            statement = statement.where(spu.status == req.status)
        async with self.session_provider.read_session(force_primary=True) as session:
            page = await self.paginator.paginate_query(
                session, statement.order_by(spu.sort, spu.id.desc()), req
            )
            if not page.items:
                return PageResult.empty(total=page.total)
            items = await self._summaries(session, page.items, public)
            return PageResult(items=items, total=page.total)

    async def _summaries(
        self, session: ManagedAsyncSession, ids: list[int], public: bool
    ) -> list[ProductSummaryBO]:
        spu = ProductSpuDO
        sku = ProductSkuDO
        image = ProductSpuImageDO
        # 先按本页商品汇总，再关联唯一的首图。多规格和多图都不扩增分页行。
        totals = (
            select(
                sku.spu_id,
                func.min(sku.price_fen).label("low"),
                func.max(sku.price_fen).label("high"),
                func.count().label("quantity"),
                func.sum(cast(sku.stock, BigInteger)).label("stock_sum"),
                func.sum(cast(sku.reserved_stock, BigInteger)).label("reserved_sum"),
            )
            .where(sku.spu_id.in_(ids))
            .group_by(sku.spu_id)
            .subquery()
        )
        visible = self._selection(public).where(spu.id.in_(ids)).subquery()
        statement = (
            select(
                spu,
                ProductCategoryDO.name,
                ProductBrandDO.name,
                image.image_url,
                totals.c.low,
                totals.c.high,
                totals.c.quantity,
                totals.c.stock_sum,
                totals.c.reserved_sum,
            )
            .join(visible, visible.c.id == spu.id)
            .join(ProductCategoryDO, ProductCategoryDO.id == spu.category_id)
            .outerjoin(ProductBrandDO, ProductBrandDO.id == spu.brand_id)
            .join(totals, totals.c.spu_id == spu.id)
            .outerjoin(image, (image.spu_id == spu.id) & (image.position == 0))
            .order_by(spu.sort, spu.id.desc())
        )
        rows = await session.execute(statement)
        return [
            ProductSummaryBO(
                item, category, brand, url, low, high, count, int(stock), int(reserved)
            )
            for item, category, brand, url, low, high, count, stock, reserved in rows
        ]

    @staticmethod
    def _specs():
        link = ProductSkuValueDO
        prop = ProductPropertyDO
        value = ProductPropertyValueDO
        return (
            select(link.sku_id, prop.id, prop.name, value.id, value.name)
            .join(prop, prop.id == link.property_id)
            .join(value, (value.id == link.value_id) & (value.property_id == prop.id))
            .order_by(link.sku_id, link.property_id)
        )

    async def purchase_details(
        self, item: ProductSpuDO, sku: ProductSkuDO
    ) -> tuple[str, str | None]:
        # 已锁 SPU 和目标 SKU。复用目录条件，不反向锁定正在检查商品引用的分类或品牌。
        visible = self._selection(True).where(
            ProductSpuDO.id == item.id, ProductSpuDO.version == item.version
        )
        image = ProductSpuImageDO
        cover = select(image.image_url).where(image.spu_id.in_(visible), image.position == 0)
        url = (await self.read_from_primary(cover)).scalar_one_or_none()
        if url is None:
            raise ServiceException(Errors.NOT_FOUND)
        rows = (
            await self.read_from_primary(self._specs().where(ProductSkuValueDO.sku_id == sku.id))
        ).all()
        key = ",".join(f"{pid}:{vid}" for _, pid, _, vid, _ in rows) if rows else "0"
        if key != sku.spec_key:
            raise ServiceException(Errors.NOT_FOUND)
        if not rows:
            return url, None
        return url, ", ".join(f"{name} / {label}" for _, _, name, _, label in rows)

    async def detail(
        self, identifier: int, *, public: bool
    ) -> tuple[ProductSummaryBO, list[str], list[ProductSkuDO], dict[int, list[SpecRespVO]]]:
        async with self.session_provider.read_session(force_primary=True) as session:
            rows = await self._summaries(session, [identifier], public)
            if not rows:
                raise ServiceException(Errors.NOT_FOUND)
            summary = rows[0]
            # READ COMMITTED 下的每一批明细都限定同一版本与可见范围。
            visible = self._selection(public).where(
                ProductSpuDO.id == identifier, ProductSpuDO.version == summary.item.version
            )
            image = ProductSpuImageDO
            images = list(
                (
                    await session.scalars(
                        select(image.image_url)
                        .where(image.spu_id.in_(visible))
                        .order_by(image.position)
                    )
                ).all()
            )
            sku = ProductSkuDO
            skus = list(
                (
                    await session.scalars(
                        select(sku).where(sku.spu_id.in_(visible)).order_by(sku.id)
                    )
                ).all()
            )
            pairs = (
                self._specs()
                .join(sku, sku.id == ProductSkuValueDO.sku_id)
                .where(sku.spu_id.in_(visible))
            )
            specs: dict[int, list[SpecRespVO]] = {s.id: [] for s in skus}
            for sid, pid, name, vid, label in await session.execute(pairs):
                specs[sid].append(
                    SpecRespVO(
                        property_id=str(pid),
                        value_id=str(vid),
                        property_name=name,
                        value_name=label,
                    )
                )
            if await session.scalar(visible) is None:
                raise ServiceException(Errors.NOT_FOUND)
            return summary, images, skus, specs
