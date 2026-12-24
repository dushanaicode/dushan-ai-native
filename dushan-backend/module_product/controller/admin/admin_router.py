from fastapi import APIRouter

from module_product.controller.admin.brand_controller import brand_router
from module_product.controller.admin.category_controller import category_router
from module_product.controller.admin.property_controller import property_router
from module_product.controller.admin.spu_controller import spu_router

admin_router = APIRouter(prefix="/admin-api/product")
admin_router.include_router(category_router)
admin_router.include_router(brand_router)
admin_router.include_router(property_router)
admin_router.include_router(spu_router)
