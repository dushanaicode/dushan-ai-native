from collections.abc import Mapping
from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from module_infra.api.file.file_api import FileApi
from module_product.api.stock.dto.product_stock_resp_dto import ProductStockRespDTO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.sku_req_vo import SkuReqVO
from module_product.controller.admin.vo.spu_create_req_vo import SpuCreateReqVO
from module_product.controller.admin.vo.spu_status_req_vo import SpuStatusReqVO
from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.dataobject.product_property_value_do import ProductPropertyValueDO
from module_product.dal.dataobject.product_sku_do import ProductSkuDO
from module_product.dal.dataobject.product_sku_value_do import ProductSkuValueDO
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.dal.dataobject.product_spu_image_do import ProductSpuImageDO
from module_product.dal.mapper.product_brand_mapper import ProductBrandMapper
from module_product.dal.mapper.product_catalog_mapper import ProductCatalogMapper
from module_product.dal.mapper.product_category_mapper import ProductCategoryMapper
from module_product.dal.mapper.product_property_mapper import ProductPropertyMapper
from module_product.dal.mapper.product_property_value_mapper import ProductPropertyValueMapper
from module_product.dal.mapper.product_sku_mapper import ProductSkuMapper
from module_product.dal.mapper.product_sku_value_mapper import ProductSkuValueMapper
from module_product.dal.mapper.product_spu_image_mapper import ProductSpuImageMapper
from module_product.dal.mapper.product_spu_mapper import ProductSpuMapper
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_product.definitions.constants.stock_types import (
    AmountFen,
    FulfillmentType,
    Identifier,
    Quantity,
    Version,
)
from module_product.definitions.enums.product_status_enum import ProductStatusEnum
from module_product.service.product_data_service import ProductDataService
from module_product.service.product_spu_service import ProductSpuService
from module_product.service.product_write import ProductWrite


@service(interface=ProductSpuService)
class ProductSpuServiceImpl(ProductSpuService):
    db: SessionProvider = Inject()
    auth: SecurityService = Inject()
    security: SecurityContext = Inject()
    catalog: ProductCatalogMapper = Inject()
    files: FileApi = Inject()
    products: ProductSpuMapper = Inject()
    skus: ProductSkuMapper = Inject()
    images: ProductSpuImageMapper = Inject()
    links: ProductSkuValueMapper = Inject()
    categories: ProductCategoryMapper = Inject()
    brands: ProductBrandMapper = Inject()
    properties: ProductPropertyMapper = Inject()
    values: ProductPropertyValueMapper = Inject()
    data: ProductDataService = Inject()

    @staticmethod
    def _combinations(skus: list[SkuReqVO]) -> dict[str, SkuReqVO]:
        if not skus:
            raise ServiceException(Errors.SKU_REQUIRED)
        dimensions = {p.property_id for p in skus[0].specs}
        if not dimensions and len(skus) != 1:
            raise ServiceException(Errors.SPEC_INVALID)
        rows: dict[str, SkuReqVO] = {}
        ids: set[int] = set()
        barcodes: set[str] = set()
        for sku in skus:
            pairs = sorted((p.property_id, p.value_id) for p in sku.specs)
            if len(pairs) != len(dimensions) or {p for p, _ in pairs} != dimensions:
                raise ServiceException(Errors.SPEC_INVALID)
            key = ",".join(f"{p}:{v}" for p, v in pairs) if pairs else "0"
            if key in rows:
                raise ServiceException(Errors.SPEC_DUPLICATE)
            rows[key] = sku
            if sku.id is not None:
                if sku.id in ids:
                    raise ServiceException(Errors.SKU_ID_INVALID)
                ids.add(sku.id)
            if sku.barcode is not None:
                if sku.barcode in barcodes:
                    raise ServiceException(Errors.BARCODE_EXISTS)
                barcodes.add(sku.barcode)
        return rows

    async def _references(
        self, category_id: int, brand_id: int | None, skus: list[SkuReqVO]
    ) -> None:
        parent_id = await self.categories.parent_id(category_id)
        if parent_id is None or parent_id == 0:
            raise ServiceException(Errors.CATEGORY_INVALID)
        parent = await self.categories.lock(parent_id)
        category = await self.categories.lock(category_id)
        if (
            parent is None
            or parent.parent_id != 0
            or parent.status != StatusEnum.ENABLE.code
            or category is None
            or category.parent_id != parent.id
            or category.status != StatusEnum.ENABLE.code
        ):
            raise ServiceException(Errors.CATEGORY_INVALID)
        if brand_id is not None:
            brand = await self.brands.lock(brand_id)
            if brand is None or brand.status != StatusEnum.ENABLE.code:
                raise ServiceException(Errors.BRAND_INVALID)
        pairs = {(p.property_id, p.value_id) for sku in skus for p in sku.specs}
        if pairs:
            prop_ids = {p for p, _ in pairs}
            props = await self.properties.lock_rows(ProductPropertyDO.id.in_(prop_ids))
            values = await self.values.lock_rows(
                ProductPropertyValueDO.id.in_({v for _, v in pairs})
            )
            if len(props) != len(prop_ids) or pairs != {(v.property_id, v.id) for v in values}:
                raise ServiceException(Errors.VALUE_INVALID)

    async def _check(
        self,
        req: SpuCreateReqVO,
        rows: dict[str, SkuReqVO],
        current: list[ProductSkuDO],
        item: ProductSpuDO | None,
    ) -> set[int]:
        if item is not None and item.status == ProductStatusEnum.ON_SALE and not req.image_urls:
            raise ServiceException(Errors.COVER_REQUIRED)
        old = {s.spec_key: s.id for s in current}
        # 只有尚不存在的组合才接受 null，移除的行在写入前释放条码。
        for key, row in rows.items():
            if old.get(key) != row.id:
                raise ServiceException(Errors.SKU_ID_INVALID)
        removed = {old[key] for key in old.keys() - rows.keys()}
        if item is not None:
            for sku in current:
                if sku.reserved_stock and (
                    sku.id in removed
                    or rows[sku.spec_key].stock < sku.reserved_stock
                    or req.fulfillment_type != item.fulfillment_type
                ):
                    raise ServiceException(Errors.STATE_INVALID)
        owners = {s.barcode: s.id for s in current if s.id not in removed and s.barcode is not None}
        for row in req.skus:
            if row.barcode in owners and owners[row.barcode] != row.id:
                raise ServiceException(Errors.BARCODE_EXISTS)
        await self._references(req.category_id, req.brand_id, req.skus)
        codes = {s.barcode for s in req.skus if s.barcode is not None}
        if codes and await self.skus.occupied(codes, None if item is None else item.id):
            raise ServiceException(Errors.BARCODE_EXISTS)
        await self.data.validate_images(
            set(req.image_urls) | {s.image_url for s in req.skus if s.image_url is not None}
        )
        return removed

    async def _remove_skus(self, ids: set[int]) -> None:
        if ids:
            await self.links.soft_delete_by_condition(ProductSkuValueDO.sku_id.in_(ids))
            await self.skus.delete_by_ids(ids)

    async def _save_children(
        self, identifier: int, rows: dict[str, SkuReqVO], urls: list[str]
    ) -> None:
        new: list[ProductSkuDO] = []
        updates: list[Mapping[str, object]] = []
        for key, sku in rows.items():
            fields = sku.to_write_dict(
                fields={
                    "price_fen",
                    "market_price_fen",
                    "cost_price_fen",
                    "stock",
                    "barcode",
                    "image_url",
                }
            )
            if sku.id is None:
                new.append(
                    ProductSkuDO(spu_id=identifier, spec_key=key, reserved_stock=0, **fields)
                )
            else:
                updates.append({"id": sku.id, **fields})
        # SPU 已加锁，旧组合不可改键，行内判重后仅全局条码可能被其他 SPU 抢占。
        with ProductWrite.unique(Errors.BARCODE_EXISTS):
            await self.skus.update_batch(updates)
            await self.skus.insert_batch(new)
        await self.links.insert_batch(
            [
                ProductSkuValueDO(
                    sku_id=sku.id, property_id=pair.property_id, value_id=pair.value_id
                )
                for sku in new
                for pair in rows[sku.spec_key].specs
            ]
        )
        await self.images.insert_batch(
            [
                ProductSpuImageDO(spu_id=identifier, position=i, image_url=url)
                for i, url in enumerate(urls)
            ]
        )

    @staticmethod
    def _fields(req: SpuCreateReqVO) -> dict[str, object]:
        return req.to_write_dict(
            fields={"name", "category_id", "brand_id", "fulfillment_type", "description", "sort"}
        )

    @override
    @transactional
    async def create_spu(self, req: SpuCreateReqVO) -> int:
        rows = self._combinations(req.skus)
        await self._check(req, rows, [], None)
        item = ProductSpuDO(**self._fields(req), status=ProductStatusEnum.OFF_SALE)
        await self.products.insert(item)
        await self._save_children(item.id, rows, req.image_urls)
        return item.id

    @override
    @transactional
    async def update_spu(self, req: SpuUpdateReqVO) -> None:
        rows = self._combinations(req.skus)
        item = ProductWrite.check_version(await self.products.lock(req.id), req.version)
        current = await self.skus.lock_rows(ProductSkuDO.spu_id == item.id)
        removed = await self._check(req, rows, current, item)
        await self.products.update_by_condition(
            {**self._fields(req), "version": item.version + 1}, ProductSpuDO.id == item.id
        )
        await self._remove_skus(removed)
        await self.images.soft_delete_by_condition(ProductSpuImageDO.spu_id == item.id)
        await self._save_children(item.id, rows, req.image_urls)

    async def _check_publish(self, item: ProductSpuDO) -> None:
        images = await self.images.lock_rows(ProductSpuImageDO.spu_id == item.id)
        if not any(image.position == 0 for image in images):
            raise ServiceException(Errors.COVER_REQUIRED)
        current = await self.skus.lock_rows(ProductSkuDO.spu_id == item.id)
        if not current:
            raise ServiceException(Errors.SKU_REQUIRED)
        # 复用保存时的字段和组合校验，按关系行重建并与持久化键对照。
        specs: dict[int, list[dict[str, str]]] = {s.id: [] for s in current}
        for pair in await self.links.lock_rows(ProductSkuValueDO.sku_id.in_(specs.keys())):
            specs[pair.sku_id].append(
                {"propertyId": str(pair.property_id), "valueId": str(pair.value_id)}
            )
        skus = [
            SkuReqVO.model_validate(
                dict(
                    id=str(s.id),
                    specs=specs[s.id],
                    priceFen=s.price_fen,
                    marketPriceFen=s.market_price_fen,
                    costPriceFen=s.cost_price_fen,
                    stock=s.stock,
                    imageUrl=s.image_url,
                    barcode=s.barcode,
                )
            )
            for s in current
        ]
        rows = self._combinations(skus)
        if {key: s.id for key, s in rows.items()} != {s.spec_key: s.id for s in current}:
            raise ServiceException(Errors.SPEC_INVALID)
        await self._references(item.category_id, item.brand_id, skus)
        await self.data.validate_images(
            {i.image_url for i in images} | {s.image_url for s in skus if s.image_url is not None}
        )

    @override
    @transactional
    async def update_status_spu(self, req: SpuStatusReqVO) -> None:
        item = ProductWrite.check_version(await self.products.lock(req.id), req.version)
        if req.status == item.status:
            raise ServiceException(Errors.STATE_INVALID)
        if req.status == ProductStatusEnum.ON_SALE:
            await self._check_publish(item)
        await self.products.update_by_condition(
            {"status": req.status, "version": item.version + 1}, ProductSpuDO.id == item.id
        )

    @override
    @transactional
    async def delete_spu(self, req: DeleteReqVO) -> None:
        item = ProductWrite.check_version(await self.products.lock(req.id), req.version)
        if item.status != ProductStatusEnum.OFF_SALE:
            raise ServiceException(Errors.STATE_INVALID)
        current = await self.skus.lock_rows(ProductSkuDO.spu_id == item.id)
        if any(s.reserved_stock for s in current):
            raise ServiceException(Errors.STATE_INVALID)
        await self._remove_skus({s.id for s in current})
        await self.images.soft_delete_by_condition(ProductSpuImageDO.spu_id == item.id)
        await self.products.delete_by_id(item.id)

    def _require_transaction(self) -> None:
        if not self.db.in_transaction():
            raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    def _account(self, domain: str) -> None:
        user = self.security.require()
        if user.realm != SecurityRealm.ACCOUNT or user.domain != domain or not user.account_enabled:
            raise SecurityException(SecurityErrorCodes.INVALID)

    async def _admin(self, *permissions: str) -> None:
        self._account("admin")
        if not await self.auth.has_permissions("trade:order:query", *permissions):
            raise SecurityException(SecurityErrorCodes.DENIED)

    async def _lock_stock(self, spu_id: int, sku_id: int) -> tuple[ProductSpuDO, ProductSkuDO]:
        item = await self.products.lock(spu_id)
        if item is None:
            raise ServiceException(Errors.NOT_FOUND)
        rows = await self.skus.lock_rows(ProductSkuDO.id == sku_id, ProductSkuDO.spu_id == spu_id)
        if not rows:
            raise ServiceException(Errors.NOT_FOUND)
        return item, rows[0]

    async def _write_stock(
        self, item: ProductSpuDO, sku: ProductSkuDO, stock: int, reserved: int
    ) -> None:
        if item.fulfillment_type == "MANUAL" and abs(sku.reserved_stock - reserved) != 1:
            raise ServiceException(Errors.STATE_INVALID)
        if not 0 <= reserved <= stock:
            raise ServiceException(Errors.STATE_INVALID)
        changed = await self.skus.update_by_condition(
            {"stock": stock, "reserved_stock": reserved},
            ProductSkuDO.id == sku.id,
            ProductSkuDO.spu_id == item.id,
            ProductSkuDO.stock == sku.stock,
            ProductSkuDO.reserved_stock == sku.reserved_stock,
        )
        if changed != 1:
            raise ServiceException(Errors.STATE_INVALID)
        advanced = await self.products.update_by_condition(
            {"version": item.version + 1},
            ProductSpuDO.id == item.id,
            ProductSpuDO.version == item.version,
        )
        if advanced != 1:
            raise ServiceException(Errors.STATE_INVALID)

    @override
    async def reserve(
        self,
        spu_id: Identifier,
        sku_id: Identifier,
        spu_version: Version,
        expected_unit_price_fen: AmountFen,
        quantity: Quantity,
        fulfillment_type: FulfillmentType,
    ) -> ProductStockRespDTO:
        self._require_transaction()
        self._account("member")
        item, sku = await self._lock_stock(spu_id, sku_id)
        if item.status != ProductStatusEnum.ON_SALE or sku.price_fen <= 0:
            raise ServiceException(Errors.NOT_FOUND)
        if (item.version, sku.price_fen, item.fulfillment_type) != (
            spu_version,
            expected_unit_price_fen,
            fulfillment_type,
        ):
            raise ServiceException(Errors.VERSION_CONFLICT)
        amount = sku.price_fen * quantity
        if (
            (fulfillment_type == "MANUAL" and quantity != 1)
            or amount > 9_999_999_999
            or quantity > sku.stock - sku.reserved_stock
        ):
            raise ServiceException(Errors.STATE_INVALID)
        cover, spec_text = await self.catalog.purchase_details(item, sku)
        if not await self.files.is_public_image_url(cover):
            raise ServiceException(Errors.NOT_FOUND)
        snapshot = ProductStockRespDTO(
            spu_id=spu_id,
            sku_id=sku_id,
            spu_version=spu_version,
            product_name=item.name,
            spec_key=sku.spec_key,
            spec_text=spec_text,
            fulfillment_type=fulfillment_type,
            quantity=quantity,
            unit_price_fen=sku.price_fen,
            amount_fen=amount,
        )
        await self._write_stock(item, sku, sku.stock, sku.reserved_stock + quantity)
        return snapshot

    @override
    async def release(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None:
        self._require_transaction()
        workload = self.security.current_workload()
        if workload is None:
            if self.security.require().domain == "member":
                self._account("member")
            else:
                await self._admin("trade:order:cancel", "pay:order:query", "pay:order:close")
        elif not (
            (
                workload.audience == "module_trade"
                and workload.capabilities == {"trade.order.reconcile"}
            )
            or (
                workload.audience == "module_pay"
                and workload.capabilities == {"pay.notice.dispatch"}
            )
        ):
            raise SecurityException(SecurityErrorCodes.DENIED)
        item, sku = await self._lock_stock(spu_id, sku_id)
        await self._write_stock(item, sku, sku.stock, sku.reserved_stock - quantity)

    @override
    async def consume(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None:
        self._require_transaction()
        self._account("admin")
        item, sku = await self._lock_stock(spu_id, sku_id)
        action = {"MANUAL": "trade:order:complete", "EXPRESS": "trade:order:ship"}[
            item.fulfillment_type
        ]
        await self._admin(action)
        await self._write_stock(item, sku, sku.stock - quantity, sku.reserved_stock - quantity)
