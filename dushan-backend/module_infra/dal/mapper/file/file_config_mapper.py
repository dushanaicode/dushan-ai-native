from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_infra.controller.admin.file.vo.config.file_config_page_req_vo import FileConfigPageReqVO
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO


@mapper()
class FileConfigMapper(BaseMapper[FileConfigDO]):
    def __init__(self):
        super().__init__(FileConfigDO)

    async def select_page(self, req_vo: FileConfigPageReqVO) -> PageResult[FileConfigDO]:
        """分页查询文件配置记录"""
        stmt = select(FileConfigDO)
        if req_vo.name:
            escaped = StrUtils.escape_like(req_vo.name)
            stmt = stmt.where(FileConfigDO.name.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.storage is not None:
            stmt = stmt.where(FileConfigDO.storage == req_vo.storage)
        if req_vo.status is not None:
            stmt = stmt.where(FileConfigDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(FileConfigDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(FileConfigDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_by_master(self) -> FileConfigDO | None:
        """查询主配置记录（master 为 True），仅查询未逻辑删除的数据"""
        stmt = select(FileConfigDO).where(FileConfigDO.master.is_(True))
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_enabled_list(self) -> list[FileConfigDO]:
        """根据条件获取文件配置列表"""
        stmt = select(FileConfigDO).where(FileConfigDO.status == StatusEnum.ENABLE.code)
        stmt = stmt.order_by(FileConfigDO.id.desc())
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_all_for_update(self) -> list[FileConfigDO]:
        """按主键升序锁定全部有效文件配置，用于校验物理根隔离与并发写串行化。"""
        stmt = select(FileConfigDO).order_by(FileConfigDO.id).with_for_update()
        result = await self.execute(stmt)
        return list(result.scalars().all())

    async def select_by_id_for_update(self, config_id: int) -> FileConfigDO | None:
        """按主键加行锁查询单个有效文件配置。"""
        stmt = select(FileConfigDO).where(FileConfigDO.id == config_id).with_for_update()
        result = await self.execute(stmt)
        return result.scalar_one_or_none()

    async def select_by_ids_for_update(self, config_ids: Sequence[int]) -> list[FileConfigDO]:
        """按主键升序一次性加行锁查询多个有效文件配置，避免批量删除死锁及快照读遗漏。"""
        ordered_ids = sorted(set(config_ids))
        if not ordered_ids:
            return []
        stmt = (
            select(FileConfigDO)
            .where(FileConfigDO.id.in_(ordered_ids))
            .order_by(FileConfigDO.id)
            .with_for_update()
        )
        result = await self.execute(stmt)
        return list(result.scalars().all())
