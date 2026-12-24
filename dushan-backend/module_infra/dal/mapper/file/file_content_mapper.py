from __future__ import annotations

from sqlalchemy import or_, select, update

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_infra.dal.dataobject.file.file_content_do import FileContentDO


@mapper()
class FileContentMapper(BaseMapper[FileContentDO]):
    def __init__(self):
        super().__init__(FileContentDO)

    async def logical_delete_by_config_id_and_path(self, config_id: int, path: str) -> None:
        """精确逻辑删除指定配置 ID 和路径的文件内容记录（逐字符匹配路径）。"""
        async with self._get_session_scope(for_write=True) as session:
            stmt = (
                select(FileContentDO)
                .where(
                    FileContentDO.config_id == config_id,
                    FileContentDO.path == path,
                    FileContentDO.deleted.is_(False),
                )
                .order_by(FileContentDO.id)
                .with_for_update()
            )
            rows = list((await session.execute(stmt)).scalars().all())
            exact_ids = [row.id for row in rows if row.config_id == config_id and row.path == path]
            if not exact_ids:
                return
            await session.execute(
                update(FileContentDO)
                .where(FileContentDO.id.in_(exact_ids), FileContentDO.deleted.is_(False))
                .values(deleted=True)
            )

    async def select_list_by_config_id_and_path(
        self, config_id: int, path: str
    ) -> list[FileContentDO]:
        """精确查询指定配置 ID 和路径的文件内容列表（强制主库读并逐字符校验路径）。"""
        stmt = select(FileContentDO).where(
            FileContentDO.config_id == config_id, FileContentDO.path == path
        )
        result = await self.read_from_primary(stmt)
        return [
            row for row in result.scalars().all() if row.config_id == config_id and row.path == path
        ]

    async def rename_path(self, config_id: int, old_path: str, new_path: str) -> int:
        """精确重命名单个文件路径，先核对精确目标不存在再按主键更新。"""
        async with self._get_session_scope(for_write=True) as session:
            stmt = (
                select(FileContentDO)
                .where(
                    FileContentDO.config_id == config_id,
                    FileContentDO.path.in_([old_path, new_path]),
                    FileContentDO.deleted.is_(False),
                )
                .order_by(FileContentDO.id)
                .with_for_update()
            )
            rows = list((await session.execute(stmt)).scalars().all())
            exact_sources = [
                row for row in rows if row.config_id == config_id and row.path == old_path
            ]
            exact_targets = [
                row for row in rows if row.config_id == config_id and row.path == new_path
            ]
            if exact_targets:
                raise FileExistsError(new_path)
            if len(exact_sources) > 1:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    msg="同一文件内容路径存在重复记录",
                    message_key="infra.file.duplicate_content",
                )
            if not exact_sources:
                return 0
            exact_sources[0].path = new_path
            await session.flush()
            return 1

    async def rename_path_prefix(self, config_id: int, old_prefix: str, new_prefix: str) -> int:
        """精确批量重命名目录前缀，逐字符核对源前缀与目标前缀冲突后再按主键更新。"""
        async with self._get_session_scope(for_write=True) as session:
            stmt = (
                select(FileContentDO)
                .where(
                    FileContentDO.config_id == config_id,
                    or_(
                        FileContentDO.path.startswith(old_prefix, autoescape=True),
                        FileContentDO.path.startswith(new_prefix, autoescape=True),
                    ),
                    FileContentDO.deleted.is_(False),
                )
                .order_by(FileContentDO.id)
                .with_for_update()
            )
            rows = list((await session.execute(stmt)).scalars().all())
            exact_sources = [
                row
                for row in rows
                if row.config_id == config_id and row.path.startswith(old_prefix)
            ]
            source_ids = {row.id for row in exact_sources}
            exact_targets = [
                row
                for row in rows
                if row.id not in source_ids
                and row.config_id == config_id
                and row.path.startswith(new_prefix)
            ]
            if exact_targets:
                raise FileExistsError(new_prefix)
            for row in exact_sources:
                row.path = new_prefix + row.path[len(old_prefix) :]
            await session.flush()
            return len(exact_sources)
