from sqlalchemy import and_, or_, select

from framework.starter_di.public import mapper
from module_product.controller.admin.vo.property_value_req_vo import PropertyValueReqVO
from module_product.dal.dataobject.product_property_value_do import ProductPropertyValueDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductPropertyValueMapper(ProductMapper[ProductPropertyValueDO]):
    def __init__(self) -> None:
        super().__init__(ProductPropertyValueDO)

    async def ordered(self, property_ids: list[int]) -> list[ProductPropertyValueDO]:
        value = ProductPropertyValueDO
        statement = select(value).where(value.property_id.in_(property_ids)).order_by(value.id)
        return list((await self.read(statement)).scalars())

    async def occupied(self, property_id: int, changes: list[PropertyValueReqVO]) -> bool:
        # 用目标列比较，保留各数据库自己的大小写和重音等值语义。
        value = ProductPropertyValueDO
        conflicts = [and_(value.name == item.name, value.id != item.id) for item in changes]
        statement = (
            select(value.id)
            .where(value.property_id == property_id, or_(*conflicts))
            .limit(1)
            .with_for_update()
        )
        return (await self.execute(statement)).scalar_one_or_none() is not None
