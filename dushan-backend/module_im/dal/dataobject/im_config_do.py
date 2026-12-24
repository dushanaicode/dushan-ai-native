from sqlalchemy import BigInteger, CheckConstraint, Integer, String, column
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO
from module_im.definitions.constants.im_constants import ImConstants


@public_data()
class ImConfigDO(BaseDO):
    __tablename__ = "im_config"
    __table_args__ = (
        CheckConstraint(column("id") == ImConstants.CONFIG_ID, name="ck_im_config_id"),
        {**BaseDO.__table_args__, "comment": "IM 接待配置"},
    )

    # 固定主键由安装种子显式写入，不生成自增序列。
    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False, comment="固定主键"
    )
    assignment_mode: Mapped[str] = mapped_column(String(5), comment="接待方式 claim / auto")
    max_concurrent_per_agent: Mapped[int] = mapped_column(Integer, comment="每名客服最大同时接待数")
    version: Mapped[int] = mapped_column(Integer, comment="配置版本")
    dispatch_no: Mapped[int] = mapped_column(BigInteger, comment="排队和接手序号")
