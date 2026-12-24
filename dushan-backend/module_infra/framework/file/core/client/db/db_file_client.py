from datetime import timezone
from functools import partial

from sqlalchemy import func, select

from framework.common.utils import StrUtils
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient


class DBFileClient(AbstractFileClient):
    def __init__(self, identifier, config, mapper):
        super().__init__(identifier, config)
        self.mapper = mapper

    async def do_init(self):
        return None

    async def upload(self, path, content, file_type):
        path = self.key(path)
        try:
            row = await self.mapper.insert(
                FileContentDO(config_id=self._id, path=path, content=content)
            )
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise FileExistsError(path) from error
            raise
        return self.format_file_url(self.config.domain, path), partial(
            self._remove_created, row.id, path
        )

    async def _remove_created(self, row_id: int, path: str) -> None:
        affected = await self.mapper.soft_delete_by_condition(
            FileContentDO.id == row_id,
            FileContentDO.config_id == self._id,
            FileContentDO.path == path,
            FileContentDO.deleted.is_(False),
        )
        if affected != 1:
            raise FileExistsError("文件内容记录已变更，保留待核")

    async def delete(self, path):
        await self.mapper.logical_delete_by_config_id_and_path(self._id, self.key(path))

    async def get_content(self, path):
        key = self.key(path)
        rows = await self.mapper.select_list_by_config_id_and_path(self._id, key)
        exact = [row for row in rows if row.path == key]
        if not exact:
            raise FileNotFoundError(key)
        if len(exact) > 1:
            raise RuntimeError(f"文件内容路径存在重复记录: {key}")
        return exact[0].content

    async def list_objects(self, prefix="", delimiter="/", marker=None, max_keys=1000):
        self._validate_list_page_args(marker, max_keys)
        prefix = self.key(prefix) if prefix else ""
        rows = (
            await self.mapper.read(
                select(
                    FileContentDO.path,
                    func.length(FileContentDO.content),
                    FileContentDO.create_time,
                )
                .where(
                    FileContentDO.config_id == self._id,
                    FileContentDO.path.like(StrUtils.escape_like(prefix) + "%", escape="\\"),
                )
                .order_by(FileContentDO.path.asc())
            )
        ).all()
        files, directories = [], set()
        for path, size, created in rows:
            if not path.startswith(prefix):
                continue
            relative = path[len(prefix) :]
            if not relative:
                continue
            if delimiter and delimiter in relative:
                directories.add(prefix + relative.split(delimiter)[0] + delimiter)
            else:
                files.append(
                    {
                        "key": path,
                        "name": relative,
                        "size": size,
                        "lastModified": (
                            created.replace(tzinfo=timezone.utc)
                            if created.tzinfo is None
                            else created
                        ).isoformat(),
                    }
                )
        directory_items = [
            {"prefix": d, "name": d[len(prefix) :].rstrip(delimiter)} for d in sorted(directories)
        ]
        return self._paginate_listing(files, directory_items, marker=marker, max_keys=max_keys)

    async def rename(self, old_key, new_key):
        old_key, new_key = self.key(old_key), self.key(new_key)
        if old_key == new_key or (old_key.endswith("/") and new_key.startswith(old_key)):
            raise ValueError("目标不能位于源目录内")
        if old_key.endswith("/"):
            return await self.mapper.rename_path_prefix(self._id, old_key, new_key)
        return await self.mapper.rename_path(self._id, old_key, new_key)
