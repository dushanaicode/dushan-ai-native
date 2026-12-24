from framework.common.contracts import SnowflakeReferenceInput
from module_product.controller.admin.vo.category_edit_req_vo import CategoryEditReqVO


class CategoryCreateReqVO(CategoryEditReqVO):
    parent_id: SnowflakeReferenceInput
