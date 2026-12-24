from typing import override

from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_di.public import Inject, service
from module_product.controller.admin.vo.sku_resp_vo import SkuRespVO
from module_product.controller.admin.vo.spu_detail_resp_vo import SpuDetailRespVO
from module_product.controller.admin.vo.spu_info_resp_vo import SpuInfoRespVO
from module_product.controller.admin.vo.spu_page_req_vo import SpuPageReqVO
from module_product.controller.admin.vo.spu_resp_vo import SpuRespVO
from module_product.controller.app.vo.public_category_resp_vo import PublicCategoryRespVO
from module_product.controller.app.vo.public_sku_resp_vo import PublicSkuRespVO
from module_product.controller.app.vo.public_spu_detail_resp_vo import PublicSpuDetailRespVO
from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO
from module_product.controller.app.vo.public_spu_resp_vo import PublicSpuRespVO
from module_product.dal.mapper.product_catalog_mapper import ProductCatalogMapper
from module_product.dal.mapper.product_category_mapper import ProductCategoryMapper
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_product.service.bo.product_summary_bo import ProductSummaryBO
from module_product.service.product_catalog_service import ProductCatalogService


@service(interface=ProductCatalogService)
class ProductCatalogServiceImpl(ProductCatalogService):
    catalog: ProductCatalogMapper = Inject()
    categories: ProductCategoryMapper = Inject()

    @override
    async def category_tree(self) -> list[PublicCategoryRespVO]:
        roots: dict[int, PublicCategoryRespVO] = {}
        for row in await self.categories.ordered(enabled_only=True):
            node = PublicCategoryRespVO(
                id=str(row.id),
                parent_id=str(row.parent_id),
                name=row.name,
                image_url=row.image_url,
                children=[],
            )
            if row.parent_id == 0:
                roots[row.id] = node
            elif row.parent_id in roots:
                roots[row.parent_id].children.append(node)
        return list(roots.values())

    @staticmethod
    def _info(row: ProductSummaryBO) -> SpuInfoRespVO:
        item = row.item
        return SpuInfoRespVO(
            id=str(item.id),
            name=item.name,
            category_id=str(item.category_id),
            category_name=row.category_name,
            brand_id=None if item.brand_id is None else str(item.brand_id),
            brand_name=row.brand_name,
            min_price_fen=row.min_price_fen,
            max_price_fen=row.max_price_fen,
        )

    @classmethod
    def _admin(cls, row: ProductSummaryBO) -> SpuRespVO:
        return SpuRespVO(
            **cls._info(row).model_dump(),
            sort=row.item.sort,
            status=row.item.status,
            version=row.item.version,
            cover_url=row.cover_url,
            sku_count=row.sku_count,
            total_stock=row.total_stock,
            reserved_stock=row.reserved_stock,
            available_stock=row.total_stock - row.reserved_stock,
        )

    @classmethod
    def _public(cls, row: ProductSummaryBO) -> PublicSpuRespVO:
        if row.cover_url is None:
            raise ServiceException(Errors.NOT_FOUND)
        return PublicSpuRespVO(
            **cls._info(row).model_dump(),
            cover_url=row.cover_url,
            in_stock=row.total_stock > row.reserved_stock,
        )

    @override
    async def page_spu(self, req: SpuPageReqVO) -> PageResult[SpuRespVO]:
        return (await self.catalog.page(req, public=False)).map(self._admin)

    @override
    async def public_page(self, req: PublicSpuPageReqVO) -> PageResult[PublicSpuRespVO]:
        return (await self.catalog.page(req, public=True)).map(self._public)

    @override
    async def get_spu(self, identifier: int) -> SpuDetailRespVO:
        row, images, skus, specs = await self.catalog.detail(identifier, public=False)
        return SpuDetailRespVO(
            **self._admin(row).model_dump(),
            fulfillment_type=row.item.fulfillment_type,
            description=row.item.description,
            image_urls=images,
            skus=[
                SkuRespVO(
                    id=str(s.id),
                    specs=specs[s.id],
                    price_fen=s.price_fen,
                    market_price_fen=s.market_price_fen,
                    cost_price_fen=s.cost_price_fen,
                    barcode=s.barcode,
                    stock=s.stock,
                    reserved_stock=s.reserved_stock,
                    available_stock=s.stock - s.reserved_stock,
                    image_url=s.image_url,
                )
                for s in skus
            ],
        )

    @override
    async def public_detail(self, identifier: int) -> PublicSpuDetailRespVO:
        row, images, skus, specs = await self.catalog.detail(identifier, public=True)
        return PublicSpuDetailRespVO(
            **self._public(row).model_dump(),
            spu_version=row.item.version,
            fulfillment_type=row.item.fulfillment_type,
            description=row.item.description,
            image_urls=images,
            skus=[
                PublicSkuRespVO(
                    id=str(s.id),
                    specs=specs[s.id],
                    price_fen=s.price_fen,
                    market_price_fen=s.market_price_fen,
                    image_url=s.image_url,
                    in_stock=s.stock > s.reserved_stock,
                )
                for s in skus
            ],
        )
