from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_product.controller.admin.vo.brand_create_req_vo import BrandCreateReqVO
from module_product.controller.admin.vo.brand_page_req_vo import BrandPageReqVO
from module_product.controller.admin.vo.brand_resp_vo import BrandRespVO
from module_product.controller.admin.vo.brand_update_req_vo import BrandUpdateReqVO
from module_product.controller.admin.vo.category_create_req_vo import CategoryCreateReqVO
from module_product.controller.admin.vo.category_resp_vo import CategoryRespVO
from module_product.controller.admin.vo.category_update_req_vo import CategoryUpdateReqVO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.property_create_req_vo import PropertyCreateReqVO
from module_product.controller.admin.vo.property_page_req_vo import PropertyPageReqVO
from module_product.controller.admin.vo.property_resp_vo import PropertyRespVO
from module_product.controller.admin.vo.property_update_req_vo import PropertyUpdateReqVO


@runtime_checkable
class ProductDataService(Protocol):
    async def validate_images(self, urls: set[str]) -> None: ...

    async def list_category(self) -> list[CategoryRespVO]: ...

    async def create_category(self, req: CategoryCreateReqVO) -> int: ...

    async def update_category(self, req: CategoryUpdateReqVO) -> None: ...

    async def delete_category(self, req: DeleteReqVO) -> None: ...

    async def page_brand(self, req: BrandPageReqVO) -> PageResult[BrandRespVO]: ...

    async def create_brand(self, req: BrandCreateReqVO) -> int: ...

    async def update_brand(self, req: BrandUpdateReqVO) -> None: ...

    async def delete_brand(self, req: DeleteReqVO) -> None: ...

    async def page_property(self, req: PropertyPageReqVO) -> PageResult[PropertyRespVO]: ...

    async def create_property(self, req: PropertyCreateReqVO) -> int: ...

    async def update_property(self, req: PropertyUpdateReqVO) -> None: ...

    async def delete_property(self, req: DeleteReqVO) -> None: ...
