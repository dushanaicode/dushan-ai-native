from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageQuery, PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_infra.controller.admin.file.vo.file.file_page_req_vo import FilePageReqVO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum


@mapper()
class FileMapper(BaseMapper[FileDO]):
    def __init__(self):
        super().__init__(FileDO)

    async def select_page(self, req_vo: FilePageReqVO) -> PageResult[FileDO]:
        """分页查询文件记录"""
        stmt = select(FileDO)
        if req_vo.path:
            escaped_path = StrUtils.escape_like(req_vo.path)
            stmt = stmt.where(FileDO.path.ilike(f"%{escaped_path}%", escape="\\"))
        if req_vo.file_type:
            escaped_type = StrUtils.escape_like(req_vo.file_type)
            stmt = stmt.where(FileDO.type.ilike(f"%{escaped_type}%", escape="\\"))
        if req_vo.config_id:
            stmt = stmt.where(FileDO.config_id == req_vo.config_id)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(FileDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(FileDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    @staticmethod
    def _require_non_negative_count(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError("文件数量统计结果无效")
        return value

    async def select_count_by_config_id(self, config_id: int) -> int:
        """根据配置ID统计文件数量"""
        stmt = select(func.count()).select_from(FileDO).where(FileDO.config_id == config_id)
        result = await self.read(stmt)
        return self._require_non_negative_count(result.scalar_one())

    async def select_public_count_by_config_id(self, config_id: int) -> int:
        """根据配置ID统计公开文件数量"""
        stmt = (
            select(func.count())
            .select_from(FileDO)
            .where(
                FileDO.config_id == config_id,
                FileDO.visibility == FileVisibilityEnum.PUBLIC.code,
            )
        )
        result = await self.read(stmt)
        return self._require_non_negative_count(result.scalar_one())

    async def select_by_storage_path(self, config_id: int, storage_path: str) -> FileDO | None:
        """根据存储配置与完整路径精确查询文件，逐字符校验存储路径相等。"""
        stmt = select(FileDO).where(
            FileDO.config_id == config_id, FileDO.storage_path == storage_path
        )
        result = await self.read(stmt)
        exact = [
            row
            for row in result.scalars().all()
            if row.config_id == config_id and row.storage_path == storage_path
        ]
        if not exact:
            return None
        if len(exact) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="同一存储路径存在重复的文件登记记录",
                message_key="infra.file.duplicate_path",
            )
        return exact[0]

    async def select_by_url(self, url: str) -> FileDO | None:
        """根据 url 精确查询文件，逐字符校验访问地址相等。"""
        stmt = select(FileDO).where(FileDO.url == url)
        result = await self.read(stmt)
        exact = [row for row in result.scalars().all() if row.url == url]
        if not exact:
            return None
        if len(exact) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="同一访问地址存在重复的文件登记记录",
                message_key="infra.file.duplicate_url",
            )
        return exact[0]

    async def select_list_by_url(self, url: str) -> list[FileDO]:
        """根据 url 精确查询文件记录列表"""
        stmt = select(FileDO).where(FileDO.url == url)
        result = await self.read(stmt)
        return [row for row in result.scalars().all() if row.url == url]

    async def select_by_config_and_prefix(
        self, config_id: int, storage_path_prefix: str
    ) -> list[FileDO]:
        """按 config_id + storage_path 精确前缀查询（逐字符核对前缀）。"""
        stmt = select(FileDO).where(
            FileDO.config_id == config_id,
            FileDO.storage_path.like(StrUtils.escape_like(storage_path_prefix) + "%", escape="\\"),
        )
        result = await self.read(stmt)
        return [
            row
            for row in result.scalars().all()
            if row.config_id == config_id and row.storage_path.startswith(storage_path_prefix)
        ]

    async def select_by_config_and_storage_paths(
        self, config_id: int, storage_paths: Sequence[str]
    ) -> list[FileDO]:
        """按 config_id 与当前页 storage_path 集合分块精确查询（逐字符核对存储路径相等）。"""
        unique_paths = list(dict.fromkeys(storage_paths))
        if not unique_paths:
            return []
        exact_set = set(unique_paths)
        matched: list[FileDO] = []
        chunk_size = 500
        for start in range(0, len(unique_paths), chunk_size):
            batch = unique_paths[start : start + chunk_size]
            stmt = select(FileDO).where(
                FileDO.config_id == config_id,
                FileDO.storage_path.in_(batch),
            )
            result = await self.read(stmt)
            matched.extend(
                row
                for row in result.scalars().all()
                if row.config_id == config_id and row.storage_path in exact_set
            )
        return matched

    async def search_files(
        self,
        config_id: int,
        keyword: str,
        search_mode: str,
        prefix: str,
        page_no: int,
        page_size: int,
    ) -> PageResult[FileDO]:
        """搜索文件（模糊/前缀）"""
        stmt = select(FileDO).where(FileDO.config_id == config_id)
        if prefix:
            stmt = stmt.where(
                FileDO.storage_path.like(StrUtils.escape_like(prefix) + "%", escape="\\")
            )
        if keyword:
            if search_mode == "prefix":
                stmt = stmt.where(
                    FileDO.name.like(StrUtils.escape_like(keyword) + "%", escape="\\")
                )
            else:
                escaped_kw = StrUtils.escape_like(keyword)
                stmt = stmt.where(FileDO.name.ilike(f"%{escaped_kw}%", escape="\\"))
        stmt = stmt.order_by(FileDO.create_time.desc(), FileDO.id.desc())
        return await self.paginate_query(stmt, PageQuery(page=page_no, page_size=page_size))
