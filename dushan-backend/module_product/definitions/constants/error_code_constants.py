from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    NOT_FOUND = ErrorCode(
        code=1_007_001_000,
        description="记录不存在或不可见，请刷新列表",
        message_key="product.error.not_found",
    )
    VERSION_CONFLICT = ErrorCode(
        code=1_007_001_001,
        description="记录已更新，请重新加载后核对修改",
        message_key="product.error.version_conflict",
    )
    NAME_EXISTS = ErrorCode(
        code=1_007_001_002,
        description="名称已存在，请修改名称",
        message_key="product.error.name_exists",
    )
    IN_USE = ErrorCode(
        code=1_007_001_003,
        description="记录仍在使用中，请先解除引用",
        message_key="product.error.in_use",
    )
    PARENT_INVALID = ErrorCode(
        code=1_007_001_004,
        description="请选择已启用的一级分类",
        message_key="product.error.parent_invalid",
    )
    CATEGORY_INVALID = ErrorCode(
        code=1_007_001_005,
        description="请选择已启用且父级可用的二级分类",
        message_key="product.error.category_invalid",
    )
    BRAND_INVALID = ErrorCode(
        code=1_007_001_006,
        description="品牌不可用，请重新选择或清除",
        message_key="product.error.brand_invalid",
    )
    VALUE_INVALID = ErrorCode(
        code=1_007_001_007,
        description="规格或规格值无效，请重新选择",
        message_key="product.error.value_invalid",
    )
    IMAGE_INVALID = ErrorCode(
        code=1_007_001_008,
        description="图片不可用，请重新上传公开图片",
        message_key="product.error.image_invalid",
    )
    SKU_REQUIRED = ErrorCode(
        code=1_007_001_009, description="至少保留一行 SKU", message_key="product.error.sku_required"
    )
    SPEC_INVALID = ErrorCode(
        code=1_007_001_010,
        description="规格维度不一致或重复，请重新选择",
        message_key="product.error.spec_invalid",
    )
    SPEC_DUPLICATE = ErrorCode(
        code=1_007_001_011,
        description="规格组合重复，请合并或删除重复行",
        message_key="product.error.spec_duplicate",
    )
    SKU_ID_INVALID = ErrorCode(
        code=1_007_001_012,
        description="SKU 编号与原组合不符，请重新加载",
        message_key="product.error.sku_id_invalid",
    )
    BARCODE_EXISTS = ErrorCode(
        code=1_007_001_013,
        description="条码重复或已被使用，请核对条码",
        message_key="product.error.barcode_exists",
    )
    STATE_INVALID = ErrorCode(
        code=1_007_001_014,
        description="当前状态不允许此操作，请刷新后重试",
        message_key="product.error.state_invalid",
    )
    COVER_REQUIRED = ErrorCode(
        code=1_007_001_015,
        description="在售商品必须有主图，请上传商品图",
        message_key="product.error.cover_required",
    )
