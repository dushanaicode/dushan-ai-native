from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class SpuInfoRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    category_id: SnowflakeIdStr
    category_name: str
    brand_id: SnowflakeIdStr | None
    brand_name: str | None
    min_price_fen: int
    max_price_fen: int
