from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_infra.api.file.file_api import FileApi
from module_product.controller.admin.vo.brand_create_req_vo import BrandCreateReqVO
from module_product.controller.admin.vo.brand_page_req_vo import BrandPageReqVO
from module_product.controller.admin.vo.brand_resp_vo import BrandRespVO
from module_product.controller.admin.vo.brand_update_req_vo import BrandUpdateReqVO
from module_product.controller.admin.vo.category_create_req_vo import CategoryCreateReqVO
from module_product.controller.admin.vo.category_edit_req_vo import CategoryEditReqVO
from module_product.controller.admin.vo.category_resp_vo import CategoryRespVO
from module_product.controller.admin.vo.category_update_req_vo import CategoryUpdateReqVO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.property_create_req_vo import PropertyCreateReqVO
from module_product.controller.admin.vo.property_page_req_vo import PropertyPageReqVO
from module_product.controller.admin.vo.property_resp_vo import PropertyRespVO
from module_product.controller.admin.vo.property_update_req_vo import PropertyUpdateReqVO
from module_product.controller.admin.vo.property_value_req_vo import PropertyValueReqVO
from module_product.controller.admin.vo.property_value_resp_vo import PropertyValueRespVO
from module_product.dal.dataobject.product_brand_do import ProductBrandDO
from module_product.dal.dataobject.product_category_do import ProductCategoryDO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.dataobject.product_property_value_do import ProductPropertyValueDO
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.dal.mapper.product_brand_mapper import ProductBrandMapper
from module_product.dal.mapper.product_category_mapper import ProductCategoryMapper
from module_product.dal.mapper.product_property_mapper import ProductPropertyMapper
from module_product.dal.mapper.product_property_value_mapper import ProductPropertyValueMapper
from module_product.dal.mapper.product_sku_value_mapper import ProductSkuValueMapper
from module_product.dal.mapper.product_spu_mapper import ProductSpuMapper
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_product.definitions.enums.product_status_enum import ProductStatusEnum
from module_product.service.product_data_service import ProductDataService
from module_product.service.product_write import ProductWrite


@service(interface=ProductDataService)
class ProductDataServiceImpl(ProductDataService):
    categories: ProductCategoryMapper = Inject()
    brands: ProductBrandMapper = Inject()
    properties: ProductPropertyMapper = Inject()
    values: ProductPropertyValueMapper = Inject()
    links: ProductSkuValueMapper = Inject()
    products: ProductSpuMapper = Inject()
    files: FileApi = Inject()

    @override
    async def validate_images(self, urls: set[str]) -> None:
        for url in urls:
            if not await self.files.is_public_image_url(url):
                raise ServiceException(Errors.IMAGE_INVALID)

    @override
    async def list_category(self) -> list[CategoryRespVO]:
        rows = await self.categories.ordered(enabled_only=False)
        return [CategoryRespVO.model_validate(item) for item in rows]

    @staticmethod
    def _require_parent(parent: ProductCategoryDO | None) -> None:
        if parent is None or parent.parent_id != 0 or parent.status != StatusEnum.ENABLE.code:
            raise ServiceException(Errors.PARENT_INVALID)

    async def _category_fields(
        self, req: CategoryEditReqVO, parent_id: int, identifier: int | None
    ) -> dict[str, object]:
        if req.image_url is not None:
            await self.validate_images({req.image_url})
        category = ProductCategoryDO
        if await self.categories.count(
            category.parent_id == parent_id, category.name == req.name, category.id != identifier
        ):
            raise ServiceException(Errors.NAME_EXISTS)
        return req.to_write_dict(fields={"name", "image_url", "sort", "status"})

    @override
    @transactional
    async def create_category(self, req: CategoryCreateReqVO) -> int:
        if req.parent_id != 0:
            self._require_parent(await self.categories.lock(req.parent_id))
        fields = await self._category_fields(req, req.parent_id, None)
        item = ProductCategoryDO(parent_id=req.parent_id, **fields)
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.categories.insert(item)
        return item.id

    @override
    @transactional
    async def update_category(self, req: CategoryUpdateReqVO) -> None:
        # 父级不可变。先定位父级，再按父、子顺序加锁，避免与新建和上架互锁。
        parent_id = await self.categories.parent_id(req.id)
        parent = await self.categories.lock(parent_id) if parent_id not in (None, 0) else None
        item = ProductWrite.check_version(await self.categories.lock(req.id), req.version)
        if req.status == StatusEnum.ENABLE.code and item.parent_id != 0:
            self._require_parent(parent)
        if req.status == StatusEnum.DISABLE.code:
            if item.parent_id == 0:
                if await self.categories.referenced(
                    ProductCategoryDO.parent_id == item.id,
                    ProductCategoryDO.status == StatusEnum.ENABLE.code,
                ):
                    raise ServiceException(Errors.IN_USE)
            elif await self.products.referenced(
                ProductSpuDO.category_id == item.id,
                ProductSpuDO.status == ProductStatusEnum.ON_SALE,
            ):
                raise ServiceException(Errors.IN_USE)
        fields = await self._category_fields(req, item.parent_id, item.id)
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.categories.update_by_condition(
                {**fields, "version": item.version + 1}, ProductCategoryDO.id == item.id
            )

    @override
    @transactional
    async def delete_category(self, req: DeleteReqVO) -> None:
        item = ProductWrite.check_version(await self.categories.lock(req.id), req.version)
        if await self.categories.referenced(
            ProductCategoryDO.parent_id == item.id
        ) or await self.products.referenced(ProductSpuDO.category_id == item.id):
            raise ServiceException(Errors.IN_USE)
        await self.categories.delete_by_id(item.id)

    @override
    async def page_brand(self, req: BrandPageReqVO) -> PageResult[BrandRespVO]:
        return (await self.brands.page(req)).convert(BrandRespVO)

    async def _brand_fields(
        self, req: BrandCreateReqVO, identifier: int | None
    ) -> dict[str, object]:
        if req.logo_url is not None:
            await self.validate_images({req.logo_url})
        if await self.brands.count(
            ProductBrandDO.name == req.name, ProductBrandDO.id != identifier
        ):
            raise ServiceException(Errors.NAME_EXISTS)
        return req.to_write_dict(fields={"name", "logo_url", "sort", "status"})

    @override
    @transactional
    async def create_brand(self, req: BrandCreateReqVO) -> int:
        item = ProductBrandDO(**await self._brand_fields(req, None))
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.brands.insert(item)
        return item.id

    @override
    @transactional
    async def update_brand(self, req: BrandUpdateReqVO) -> None:
        item = ProductWrite.check_version(await self.brands.lock(req.id), req.version)
        if req.status == StatusEnum.DISABLE.code and await self.products.referenced(
            ProductSpuDO.brand_id == item.id, ProductSpuDO.status == ProductStatusEnum.ON_SALE
        ):
            raise ServiceException(Errors.IN_USE)
        fields = await self._brand_fields(req, item.id)
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.brands.update_by_condition(
                {**fields, "version": item.version + 1}, ProductBrandDO.id == item.id
            )

    @override
    @transactional
    async def delete_brand(self, req: DeleteReqVO) -> None:
        item = ProductWrite.check_version(await self.brands.lock(req.id), req.version)
        if await self.products.referenced(ProductSpuDO.brand_id == item.id):
            raise ServiceException(Errors.IN_USE)
        await self.brands.delete_by_id(item.id)

    @override
    @transactional
    async def page_property(self, req: PropertyPageReqVO) -> PageResult[PropertyRespVO]:
        page = await self.properties.page(req)
        values: dict[int, list[PropertyValueRespVO]] = {p.id: [] for p in page.items}
        if values:
            for row in await self.values.ordered(list(values)):
                values[row.property_id].append(PropertyValueRespVO.model_validate(row))
        return page.map(
            lambda p: PropertyRespVO(
                id=str(p.id), name=p.name, version=p.version, values=values[p.id]
            )
        )

    async def _check_names(self, req: PropertyCreateReqVO, identifier: int | None) -> None:
        if len({v.name for v in req.values}) != len(req.values) or await self.properties.count(
            ProductPropertyDO.name == req.name, ProductPropertyDO.id != identifier
        ):
            raise ServiceException(Errors.NAME_EXISTS)

    async def _add_values(self, identifier: int, values: list[PropertyValueReqVO]) -> None:
        await self.values.insert_batch(
            [
                ProductPropertyValueDO(property_id=identifier, name=v.name)
                for v in values
                if v.id is None
            ]
        )

    @override
    @transactional
    async def create_property(self, req: PropertyCreateReqVO) -> int:
        if any(v.id is not None for v in req.values):
            raise ServiceException(Errors.VALUE_INVALID)
        await self._check_names(req, None)
        item = ProductPropertyDO(name=req.name)
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.properties.insert(item)
            await self._add_values(item.id, req.values)
        return item.id

    @override
    @transactional
    async def update_property(self, req: PropertyUpdateReqVO) -> None:
        item = ProductWrite.check_version(await self.properties.lock(req.id), req.version)
        current = {
            v.id: v.name
            for v in await self.values.lock_rows(ProductPropertyValueDO.property_id == req.id)
        }
        kept = [v.id for v in req.values if v.id is not None]
        if len(kept) != len(set(kept)) or not set(kept) <= current.keys():
            raise ServiceException(Errors.VALUE_INVALID)
        removed = current.keys() - set(kept)
        changed = [v for v in req.values if v.id is None or current[v.id] != v.name]
        used = await self.links.used_values(set(current))
        if (used and req.name != item.name) or used & removed or any(v.id in used for v in changed):
            raise ServiceException(Errors.IN_USE)
        await self._check_names(req, item.id)
        if changed and await self.values.occupied(item.id, changed):
            raise ServiceException(Errors.NAME_EXISTS)
        with ProductWrite.unique(Errors.NAME_EXISTS):
            await self.properties.update_by_condition(
                {"name": req.name, "version": item.version + 1}, ProductPropertyDO.id == item.id
            )
            await self.values.delete_by_ids(removed)
            await self.values.update_batch(
                [{"id": v.id, "name": v.name} for v in changed if v.id is not None]
            )
            await self._add_values(item.id, changed)

    @override
    @transactional
    async def delete_property(self, req: DeleteReqVO) -> None:
        item = ProductWrite.check_version(await self.properties.lock(req.id), req.version)
        values = await self.values.lock_rows(ProductPropertyValueDO.property_id == item.id)
        if await self.links.used_values({v.id for v in values}):
            raise ServiceException(Errors.IN_USE)
        await self.values.delete_by_ids([v.id for v in values])
        await self.properties.delete_by_id(item.id)
