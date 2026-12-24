from __future__ import annotations

import hashlib
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, override
from urllib.parse import quote
from uuid import uuid4

from loguru import logger
from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.common.utils import CleanupUtils
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from module_infra.controller.admin.file.vo.file.file_list_objects_resp_vo import (
    FileListObjectsRespVO,
)
from module_infra.controller.admin.file.vo.file.file_object_vo import FileObjectVO
from module_infra.controller.admin.file.vo.file.file_page_req_vo import FilePageReqVO
from module_infra.controller.admin.file.vo.file.file_resp_vo import FileRespVO
from module_infra.controller.admin.file.vo.file.file_search_req_vo import FileSearchReqVO
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient
from module_infra.framework.file.core.client.db.db_file_client import DBFileClient
from module_infra.framework.file.core.client.file_client import CopyResult, FileClient, UploadResult
from module_infra.framework.file.core.client.ftp.ftp_file_client import FtpFileClient
from module_infra.framework.file.core.client.local.local_file_client import LocalFileClient
from module_infra.framework.file.core.client.s3.s3_file_client import S3FileClient
from module_infra.framework.file.core.client.sftp.sftp_file_client import SftpFileClient
from module_infra.framework.file.core.utils.file_type_utils import FileTypeUtils
from module_infra.service.file.bo.file_content_bo import FileContentBO
from module_infra.service.file.file_config_service import FileConfigService
from module_infra.service.file.file_service import MAX_GENERAL_UPLOAD_SIZE, FileService
from module_infra.util.file.file_utils import FileUtils


@service(interface=FileService)
class FileServiceImpl(FileService):
    PATH_SUFFIX_TIMESTAMP_ENABLE: bool = True
    MAX_GENERAL_UPLOAD_SIZE: int = MAX_GENERAL_UPLOAD_SIZE
    MAX_BATCH_DELETE_KEYS: int = 100
    MAX_STORAGE_PATH_LENGTH: int = 1000
    MAX_DB_STORAGE_PATH_LENGTH: int = 255
    file_mapper: FileMapper = Inject()
    file_config_service: FileConfigService = Inject()
    database: SessionProvider = Inject()

    @staticmethod
    def _registration_outcome(
        error: BaseException, registration_complete: bool
    ) -> TransactionOutcome:
        """上传和改名只按本次登记的确定结果清理，独立分支的未知结果优先。"""
        errors = tuple(iter_transaction_errors(error))
        if any(isinstance(item, (TimeoutError, ConnectionError)) for item in errors):
            return TransactionOutcome.UNKNOWN
        outcome = database_outcome(errors)
        if outcome is None:
            # 登记返回后的普通错误不能证明事务回滚。
            if registration_complete:
                return TransactionOutcome.UNKNOWN
            return TransactionOutcome.ROLLED_BACK
        # 普通包装可沿显式原因传递结论。独立的未定分支不能借用另一分支的结果。
        if any(
            not isinstance(item, DatabaseException) and item.__cause__ is None for item in errors
        ):
            return TransactionOutcome.UNKNOWN
        if outcome is TransactionOutcome.COMMITTED and not registration_complete:
            # 更新尚未完成，内层事务提交不能证明本次登记已提交。
            return TransactionOutcome.UNKNOWN
        return outcome

    @staticmethod
    async def _lock_config_row(session: Any, config_id: int) -> None:
        result = await session.execute(
            select(FileConfigDO.id)
            .where(
                FileConfigDO.id == config_id,
                FileConfigDO.status == StatusEnum.ENABLE.code,
            )
            .with_for_update()
        )
        if result.scalar_one_or_none() is None:
            raise ServiceException(
                ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS,
                config_id,
                msg="文件配置({})不存在",
                message_key="infra.file.config_missing",
            )

    @staticmethod
    def _unpack_list_objects_result(
        raw: object,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool, str]:
        if not isinstance(raw, Mapping):
            raise ValueError("文件清单协议错误：存储客户端返回值必须为映射对象")
        required_keys = ("files", "directories", "isTruncated", "nextMarker")
        for key in required_keys:
            if key not in raw:
                raise ValueError(f"文件清单协议错误：缺少必有字段 {key}")
        files = raw["files"]
        directories = raw["directories"]
        is_truncated = raw["isTruncated"]
        next_marker = raw["nextMarker"]
        if not isinstance(files, list) or not isinstance(directories, list):
            raise ValueError("文件清单协议错误：files 与 directories 必须为列表")
        if not isinstance(is_truncated, bool):
            raise ValueError("文件清单协议错误：isTruncated 必须为布尔值")
        if not isinstance(next_marker, str):
            raise ValueError("文件清单协议错误：nextMarker 必须为字符串")
        if is_truncated and not next_marker:
            raise ValueError("文件清单协议错误：截断结果缺少续页标识 nextMarker")
        return files, directories, is_truncated, next_marker

    @staticmethod
    def _index_unique_registrations(rows: list[FileDO]) -> dict[str, FileDO]:
        indexed: dict[str, FileDO] = {}
        for row in rows:
            if row.storage_path in indexed:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    msg="同一存储路径存在重复的文件登记记录",
                    message_key="infra.file.duplicate_path",
                )
            indexed[row.storage_path] = row
        return indexed

    @classmethod
    async def _collect_directory_tree(
        cls, file_client: FileClient, prefix: str
    ) -> tuple[list[str], list[str]]:
        """完整预检目录树，收集全部物理文件与后序子目录；任何层级截断立即报错。"""
        normalized_root = AbstractFileClient.key(prefix)
        visited: set[str] = set()
        tree_files: list[str] = []
        tree_dirs: list[str] = []

        async def _walk(current_prefix: str) -> None:
            if current_prefix in visited:
                raise ValueError(f"目录列举出现重复前缀: {current_prefix}")
            visited.add(current_prefix)
            raw = await file_client.list_objects(prefix=current_prefix, delimiter="/")
            files, directories, is_truncated, _ = cls._unpack_list_objects_result(raw)
            if is_truncated:
                raise ValueError("目录超过单次列举上限，请分批删除")
            for directory in directories:
                child_prefix = AbstractFileClient.key(directory["prefix"])
                await _walk(child_prefix)
            for entry in files:
                file_key = AbstractFileClient.key(entry["key"])
                if not file_key.startswith(current_prefix):
                    raise ValueError(f"存储列举结果越出目标目录范围: {file_key}")
                tree_files.append(file_key)
            tree_dirs.append(current_prefix)

        await _walk(normalized_root)
        return tree_files, tree_dirs

    @override
    async def get_file_page(self, req_vo: FilePageReqVO) -> PageResult[FileDO]:
        return await self.file_mapper.select_page(req_vo)

    @override
    async def create_file(
        self,
        content: bytes,
        visibility: FileVisibilityEnum,
        name: str | None = None,
        directory: str | None = None,
        type_hint: str | None = None,
        path: str | None = None,
        config_id: int | None = None,
    ) -> str:
        """保存文件并返回访问 URL。config_id 不传则使用 master 配置"""
        _, url = await self.create_file_with_id(
            content=content,
            visibility=visibility,
            name=name,
            directory=directory,
            type_hint=type_hint,
            path=path,
            config_id=config_id,
        )
        return url

    @override
    async def create_business_file(
        self, content: bytes, name: str | None, usage: FileUploadUsageEnum
    ) -> str:
        """按服务端检测的内容类型和用途限制上传。"""
        mime_type = self._validate_usage_upload(content, usage)
        return await self.create_file(
            content=content,
            visibility=usage.visibility,
            name=name,
            directory=f"usage/{usage.code}",
            type_hint=mime_type,
        )

    @override
    async def create_app_avatar_file(self, content: bytes, name: str | None) -> str:
        """会员端固定按头像用途上传，返回规范公开访问地址。"""
        usage = FileUploadUsageEnum.AVATAR
        mime_type = self._validate_usage_upload(content, usage)
        extension = FileTypeUtils.get_extension(mime_type)
        if extension is None:
            raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED)
        generated_name = f"{uuid4().hex}{extension}"
        sanitized_original_name = FileUtils.sanitize_original_name(
            name,
            generated_name,
            max_length=FileUtils.AVATAR_ORIGINAL_NAME_MAX_LENGTH,
        )
        _, url, _, _ = await self._save_file(
            content=content,
            visibility=usage.visibility,
            name=generated_name,
            original_name=sanitized_original_name,
            type_hint=mime_type,
            path=f"usage/{usage.code}/{generated_name}",
        )
        return url

    async def delete_file(self, file_id):
        row = await self._validate_file_exists(file_id)
        async with self._lease_file_client(row.config_id) as client:
            if isinstance(client, DBFileClient):
                async with self.database.transaction() as session:
                    await self._lock_config_row(session, row.config_id)
                    current = await self._validate_file_exists(file_id)
                    await self.file_mapper.delete_by_id(current.id)
                    await client.delete(current.storage_path)
                return
            async with self.database.transaction() as session:
                await self._lock_config_row(session, row.config_id)
                current = await self._validate_file_exists(file_id)
                storage_path = current.storage_path
                await self.file_mapper.delete_by_id(current.id)
            await client.delete(storage_path)

    async def delete_file_batch(self, ids):
        rows = await self.file_mapper.select_by_ids(ids)
        if not rows:
            return 0
        async with AsyncExitStack() as stack:
            clients_by_config: dict[int, FileClient] = {}
            for config_id in sorted({row.config_id for row in rows}):
                clients_by_config[config_id] = await stack.enter_async_context(
                    self._lease_file_client(config_id)
                )
            external_deletes: list[tuple[FileClient, str]] = []
            async with self.database.transaction() as session:
                for config_id in sorted(clients_by_config):
                    await self._lock_config_row(session, config_id)
                current_rows = await self.file_mapper.select_by_ids([row.id for row in rows])
                for row in current_rows:
                    client = clients_by_config[row.config_id]
                    await self.file_mapper.delete_by_id(row.id)
                    if isinstance(client, DBFileClient):
                        await client.delete(row.storage_path)
                    else:
                        external_deletes.append((client, row.storage_path))
            for client, storage_path in external_deletes:
                await client.delete(storage_path)
            return len(current_rows)

    @override
    async def delete_file_by_storage_path(self, config_id: int, storage_path: str) -> bool:
        """删除指定配置与路径的已登记文件，无元数据时返回 False。"""
        if not storage_path:
            return False
        normalized_path = AbstractFileClient.key(storage_path)
        if normalized_path.endswith("/"):
            return False
        file_obj = await self.file_mapper.select_by_storage_path(config_id, normalized_path)
        if file_obj is None:
            return False
        async with self._lease_file_client(file_obj.config_id) as file_client:
            if isinstance(file_client, DBFileClient):
                async with self.database.transaction() as session:
                    await self._lock_config_row(session, config_id)
                    current = await self.file_mapper.select_by_storage_path(
                        config_id, normalized_path
                    )
                    if current is None:
                        return False
                    await self.file_mapper.delete_by_id(current.id)
                    await file_client.delete(current.storage_path)
                return True
            async with self.database.transaction() as session:
                await self._lock_config_row(session, config_id)
                current = await self.file_mapper.select_by_storage_path(config_id, normalized_path)
                if current is None:
                    return False
                exact_path = current.storage_path
                await self.file_mapper.delete_by_id(current.id)
            await file_client.delete(exact_path)
            return True

    @override
    async def find_file(
        self, config_id: int, path: str, *, public_only: bool
    ) -> FileContentBO | None:
        """先规范键并逐字符核对已登记的文件记录与可见性，再按已核准键读取内容。"""
        try:
            normalized_path = AbstractFileClient.key(path)
        except ValueError:
            return None
        if normalized_path.endswith("/"):
            return None
        file_obj = await self.file_mapper.select_by_storage_path(config_id, normalized_path)
        if (
            file_obj is None
            or file_obj.config_id != config_id
            or file_obj.storage_path != normalized_path
            or (public_only and file_obj.visibility != FileVisibilityEnum.PUBLIC.code)
        ):
            return None
        async with self._lease_file_client(file_obj.config_id) as file_client:
            try:
                content = await file_client.get_content(file_obj.storage_path)
            except FileNotFoundError:
                return None
            return FileContentBO(name=file_obj.name, type=file_obj.type, content=content)

    @override
    async def is_public_image_url(self, url: str) -> bool:
        """判断地址是否为已登记的公开安全图片文件（校验可见性、允许的 MIME 与大小上限）。"""
        files = await self.file_mapper.select_list_by_url(url)
        max_size = FileUploadUsageEnum.AVATAR.max_size
        return any(
            item.url == url
            and item.visibility == FileVisibilityEnum.PUBLIC.code
            and FileUploadUsageEnum.AVATAR.allows_mime_type(item.type)
            and isinstance(item.size, int)
            and not isinstance(item.size, bool)
            and 0 < item.size <= max_size
            for item in files
        )

    @override
    async def get_file_count_by_config_id(self, config_id: int) -> int:
        return await self.file_mapper.select_count_by_config_id(config_id)

    @override
    async def create_file_with_id(
        self,
        content: bytes,
        visibility: FileVisibilityEnum,
        name: str | None = None,
        directory: str | None = None,
        type_hint: str | None = None,
        path: str | None = None,
        config_id: int | None = None,
    ) -> tuple[int, str]:
        """创建文件并返回文件ID和访问URL"""
        file_id, url, _, _ = await self.create_file_full(
            content=content,
            visibility=visibility,
            name=name,
            directory=directory,
            type_hint=type_hint,
            path=path,
            config_id=config_id,
        )
        return (file_id, url)

    @override
    async def create_file_full(
        self,
        content: bytes,
        visibility: FileVisibilityEnum,
        name: str | None = None,
        directory: str | None = None,
        type_hint: str | None = None,
        path: str | None = None,
        config_id: int | None = None,
    ) -> tuple[int, str, int, str]:
        """核心文件创建逻辑：计算类型、生成路径、上传、保存记录，返回完整信息"""
        return await self._save_file(
            content=content,
            visibility=visibility,
            name=name,
            directory=directory,
            type_hint=type_hint,
            path=path,
            config_id=config_id,
        )

    @staticmethod
    def _resolve_upload_mime_type(content: bytes, name: str | None, type_hint: str | None) -> str:
        """解析上传文件 MIME 类型；显式传入 image/* 提示时必须与魔数检测一致并返回规范小写主类型。"""
        if type_hint:
            normalized_hint = type_hint.partition(";")[0].strip().lower()
            if not normalized_hint:
                raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED)
            if normalized_hint.startswith("image/"):
                detected = FileTypeUtils.detect_mime_type_from_content(content)
                if detected is None or detected.lower() != normalized_hint:
                    raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED)
            return normalized_hint
        return FileTypeUtils.get_mime_type(content, name)

    @asynccontextmanager
    async def _lease_file_client_with_snapshot(
        self, config_id: int | None
    ) -> AsyncIterator[tuple[FileClient, FileConfigDO]]:
        lookup_id = config_id if config_id is not None else 0
        async with self.file_config_service.lease_file_client_with_snapshot(lookup_id) as pair:
            if pair is None:
                if config_id is not None:
                    raise ServiceException(
                        ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS,
                        config_id,
                        msg="文件配置({})不存在",
                        message_key="infra.file.config_missing",
                    )
                raise ServiceException(
                    ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS,
                    msg="文件客户端(master)配置不存在",
                    message_key="infra.file.master_missing",
                )
            yield pair

    async def _save_file(
        self,
        content: bytes,
        visibility: FileVisibilityEnum,
        *,
        name: str | None = None,
        original_name: str | None = None,
        directory: str | None = None,
        type_hint: str | None = None,
        path: str | None = None,
        config_id: int | None = None,
    ) -> tuple[int, str, int, str]:
        if not content:
            raise ServiceException(ErrorCodeConstants.FILE_IS_EMPTY)
        if len(content) > self.MAX_GENERAL_UPLOAD_SIZE:
            raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED)
        actual_file_type = self._resolve_upload_mime_type(content, name, type_hint)
        base_name_for_db = FileUtils.resolve_file_name(name, content, actual_file_type)
        async with self._lease_file_client_with_snapshot(config_id) as (
            file_client,
            config_snapshot,
        ):
            is_db_storage = isinstance(file_client, DBFileClient)
            if not is_db_storage and self.database.in_transaction():
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT, msg="外部存储上传不能在外层事务中执行"
                )
            if isinstance(file_client, FtpFileClient):
                # FTP STOR 对命名目标无排他语义，存在性预查也无法防止并发覆盖。
                raise ServiceException(
                    GlobalErrorCodeConstants.NOT_IMPLEMENTED,
                    msg="当前 FTP 存储不支持排他创建文件",
                    message_key="infra.file.ftp_exclusive_unsupported",
                )
            if path is not None:
                actual_storage_path = AbstractFileClient.key(path)
                if actual_storage_path.endswith("/"):
                    raise IllegalArgumentException(
                        msg="文件路径不能以目录分隔符结尾",
                        message_key="infra.file.trailing_separator",
                    )
            else:
                url_prefix = (
                    self._build_private_file_url(file_client.get_id(), "")
                    if visibility is FileVisibilityEnum.PRIVATE
                    else file_client.public_url_prefix()
                )
                max_encoded_path_length = FileUtils.MAX_URL_LENGTH - len(url_prefix)
                actual_storage_path = AbstractFileClient.key(
                    FileUtils.generate_storage_path(
                        base_name_for_db,
                        directory,
                        self.PATH_SUFFIX_TIMESTAMP_ENABLE,
                        max_encoded_path_length=max_encoded_path_length,
                    )
                )
            persisted_original_name = (
                original_name
                if original_name is not None
                else FileUtils.sanitize_original_name(
                    name, base_name_for_db, max_length=FileUtils.FILE_NAME_MAX_LENGTH
                )
            )
            is_public = visibility is FileVisibilityEnum.PUBLIC
            if is_db_storage:
                async with self.database.transaction():
                    await self.file_config_service.verify_upload_config_locked(
                        config_snapshot, public_file=is_public
                    )
                    url, _ = await self._upload_and_resolve_url(
                        file_client,
                        actual_storage_path=actual_storage_path,
                        content=content,
                        file_type=actual_file_type,
                        visibility=visibility,
                    )
                    file_obj = self._build_file_do(
                        config_id=file_client.get_id(),
                        name=base_name_for_db,
                        original_name=persisted_original_name,
                        storage_path=actual_storage_path,
                        url=url,
                        visibility=visibility,
                        file_type=actual_file_type,
                        size=len(content),
                    )
                    await self.file_mapper.insert(file_obj)
            else:
                url, rollback = await self._upload_and_resolve_url(
                    file_client,
                    actual_storage_path=actual_storage_path,
                    content=content,
                    file_type=actual_file_type,
                    visibility=visibility,
                )
                inserted = False
                try:
                    file_obj = self._build_file_do(
                        config_id=file_client.get_id(),
                        name=base_name_for_db,
                        original_name=persisted_original_name,
                        storage_path=actual_storage_path,
                        url=url,
                        visibility=visibility,
                        file_type=actual_file_type,
                        size=len(content),
                    )
                    async with self.database.transaction():
                        await self.file_config_service.verify_upload_config_locked(
                            config_snapshot, public_file=is_public
                        )
                        await self.file_mapper.insert(file_obj)
                        inserted = True
                except BaseException as error:
                    outcome = self._registration_outcome(error, inserted)
                    if outcome is TransactionOutcome.COMMITTED:
                        raise
                    if rollback is None or outcome not in {
                        TransactionOutcome.NOT_EXECUTED,
                        TransactionOutcome.ROLLED_BACK,
                    }:
                        logger.warning(
                            "上传对象保留待核：config_id={}，path_sha256={}，reason={}",
                            file_client.get_id(),
                            hashlib.sha256(actual_storage_path.encode()).hexdigest(),
                            "no_object_identity" if rollback is None else "transaction_uncertain",
                        )
                        raise
                    cleanup_error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                        rollback, "清理入库失败的上传文件"
                    )
                    if cleanup_error is not None:
                        logger.warning(
                            "上传对象清理失败待核：config_id={}，path_sha256={}，error_type={}",
                            file_client.get_id(),
                            hashlib.sha256(actual_storage_path.encode()).hexdigest(),
                            type(cleanup_error).__name__,
                        )
                    if cancellation is not None:
                        raise cancellation from error
                    raise
            return (file_obj.id, url, file_obj.config_id, actual_storage_path)

    @override
    async def presign_get_url(self, url: str, expiration_seconds: int | None = None) -> str:
        """生成文件预签名地址，用于读取"""
        if not url:
            raise IllegalArgumentException(
                msg="URL 不能为空", message_key="infra.file.url_required"
            )
        file_obj = await self.file_mapper.select_by_url(url)
        if file_obj is None:
            raise ServiceException(
                ErrorCodeConstants.FILE_NOT_EXISTS,
                url,
                msg="文件不存在: {}",
                message_key="infra.file.url_missing",
            )
        if file_obj.visibility == FileVisibilityEnum.PRIVATE.code:
            return file_obj.url
        async with self._lease_file_client(file_obj.config_id) as file_client:
            if not isinstance(file_client, S3FileClient):
                return file_obj.url
            return await file_client.presign_get_url(file_obj.storage_path, expiration_seconds)

    @override
    async def list_objects(
        self,
        config_id: int,
        prefix: str,
        delimiter: str,
        marker: str | None = None,
        max_keys: int = 1000,
    ) -> FileListObjectsRespVO:
        """列举指定存储配置下的目录和文件"""
        normalized_prefix = AbstractFileClient.key(prefix) if prefix else ""
        if isinstance(max_keys, bool) or not isinstance(max_keys, int) or not 1 <= max_keys <= 1000:
            raise IllegalArgumentException(
                msg="max_keys 必须是 1 到 1000 之间的整数", message_key="infra.file.page_size"
            )
        if marker is not None and (
            not isinstance(marker, str) or (marker != "" and not marker.strip())
        ):
            raise IllegalArgumentException(
                msg="目录续页游标格式无效", message_key="validation.infra.file.invalid_cursor"
            )
        async with self._lease_file_client(config_id) as file_client:
            if not isinstance(file_client, S3FileClient) and marker:
                try:
                    AbstractFileClient._validate_list_page_args(marker, max_keys)
                except ValueError as error:
                    raise IllegalArgumentException(
                        msg=str(error), message_key="validation.infra.file.invalid_cursor"
                    ) from error
            raw = await file_client.list_objects(
                prefix=normalized_prefix,
                delimiter=delimiter,
                marker=marker,
                max_keys=max_keys,
            )
            files, directories, is_truncated, next_marker = self._unpack_list_objects_result(raw)
            objects: list[FileObjectVO] = []
            for d in directories:
                objects.append(FileObjectVO(key=d["prefix"], name=d["name"], is_directory=True))
            db_files = await self.file_mapper.select_by_config_and_storage_paths(
                config_id, [f["key"] for f in files]
            )
            db_file_map = self._index_unique_registrations(db_files)
            for f in files:
                file_key = f["key"]
                file_name = f["name"]
                db_file = db_file_map[file_key] if file_key in db_file_map else None
                file_type = (
                    db_file.type if db_file else FileTypeUtils.get_mime_type_from_name(file_name)
                )
                file_url = None
                if db_file is not None:
                    if db_file.visibility == FileVisibilityEnum.PRIVATE.code or not isinstance(
                        file_client, S3FileClient
                    ):
                        file_url = db_file.url
                    else:
                        file_url = await file_client.presign_get_url(db_file.storage_path)
                objects.append(
                    FileObjectVO(
                        key=file_key,
                        name=db_file.name if db_file else file_name,
                        size=f.get("size"),
                        last_modified=f.get("lastModified"),
                        type=file_type,
                        is_directory=False,
                        url=file_url,
                        visibility=db_file.visibility if db_file is not None else None,
                    )
                )
            return FileListObjectsRespVO(
                objects=objects,
                is_truncated=is_truncated,
                next_marker=next_marker,
                current_prefix=normalized_prefix,
            )

    @override
    async def create_directory(self, config_id: int, directory_path: str) -> None:
        """在指定存储配置下创建目录"""
        if not directory_path:
            raise IllegalArgumentException(
                msg="目录路径不能为空", message_key="infra.file.directory_required"
            )
        if not directory_path.endswith("/"):
            directory_path += "/"
        normalized_dir = AbstractFileClient.key(directory_path)
        async with self._lease_file_client(config_id) as file_client:
            try:
                await file_client.upload(
                    path=normalized_dir, content=b"", file_type="application/x-directory"
                )
            except FileExistsError as error:
                raise ServiceException(ErrorCodeConstants.FILE_PATH_EXISTS) from error

    @override
    async def search_files(self, req_vo: FileSearchReqVO) -> PageResult[FileRespVO]:
        """搜索文件（模糊/前缀），委托给 FileMapper"""
        page = await self.file_mapper.search_files(
            config_id=req_vo.config_id,
            keyword=req_vo.keyword,
            search_mode=req_vo.search_mode,
            prefix=req_vo.prefix,
            page_no=req_vo.page,
            page_size=req_vo.page_size,
        )
        result = page.convert(FileRespVO)
        async with self._lease_file_client(req_vo.config_id) as file_client:
            for item in result.items:
                if item.visibility is FileVisibilityEnum.PUBLIC and isinstance(
                    file_client, S3FileClient
                ):
                    item.url = await file_client.presign_get_url(item.path)
            return result

    @override
    async def delete_by_key(self, config_id: int, key: str) -> None:
        """通过存储配置ID和文件key删除已登记文件或已完整归属目录"""
        await self._delete_keys(config_id, [key])

    @override
    async def delete_by_keys(self, config_id: int, keys: list[str]) -> int:
        """整批预检归属后，批量删除已登记文件或目录"""
        if not keys:
            return 0
        if len(keys) > self.MAX_BATCH_DELETE_KEYS:
            raise IllegalArgumentException(
                msg="单次批量删除数量不能超过 {} 项",
                message_key="infra.file.batch_limit",
                format_args=(self.MAX_BATCH_DELETE_KEYS,),
            )
        await self._delete_keys(config_id, keys)
        return len(keys)

    async def _delete_keys(self, config_id: int, keys: list[str]) -> None:
        normalized_keys = [AbstractFileClient.key(raw_key) for raw_key in keys]
        async with self._lease_file_client(config_id) as file_client:
            physical_files_to_delete: list[str] = []
            physical_dirs_to_delete: list[str] = []
            seen_files: set[str] = set()
            seen_dirs: set[str] = set()

            async with self.database.transaction() as session:
                await self._lock_config_row(session, config_id)
                rows_to_delete: dict[int, FileDO] = {}
                for normalized_key in normalized_keys:
                    if normalized_key.endswith("/"):
                        tree_files, tree_dirs = await self._collect_directory_tree(
                            file_client, normalized_key
                        )
                        db_rows = await self.file_mapper.select_by_config_and_prefix(
                            config_id, normalized_key
                        )
                        registered_map = self._index_unique_registrations(db_rows)
                        if not registered_map:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                normalized_key,
                                msg="目录下不存在当前配置已登记的文件: {}",
                                message_key="infra.file.directory_unregistered",
                            )
                        unregistered = [item for item in tree_files if item not in registered_map]
                        if unregistered:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                unregistered[0],
                                msg="目录包含未登记或不属于当前配置的对象: {}",
                                message_key="infra.file.unregistered_object",
                            )
                        for row in registered_map.values():
                            rows_to_delete[row.id] = row
                        for file_path in tree_files:
                            if file_path not in seen_files:
                                seen_files.add(file_path)
                                physical_files_to_delete.append(file_path)
                        for dir_path in tree_dirs:
                            if dir_path not in seen_dirs:
                                seen_dirs.add(dir_path)
                                physical_dirs_to_delete.append(dir_path)
                    else:
                        db_file = await self.file_mapper.select_by_storage_path(
                            config_id, normalized_key
                        )
                        if db_file is None:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                normalized_key,
                                msg="文件未登记或不属于当前配置: {}",
                                message_key="infra.file.unregistered_file",
                            )
                        rows_to_delete[db_file.id] = db_file
                        if db_file.storage_path not in seen_files:
                            seen_files.add(db_file.storage_path)
                            physical_files_to_delete.append(db_file.storage_path)

                ordered_dirs = sorted(
                    physical_dirs_to_delete, key=lambda item: (-item.count("/"), item)
                )
                for row in rows_to_delete.values():
                    await self.file_mapper.delete_by_id(row.id)
                if isinstance(file_client, DBFileClient):
                    for file_path in physical_files_to_delete:
                        await file_client.delete(file_path)
                    for dir_path in ordered_dirs:
                        await file_client.delete(dir_path)
                    return

            ordered_dirs = sorted(
                physical_dirs_to_delete, key=lambda item: (-item.count("/"), item)
            )
            for file_path in physical_files_to_delete:
                await file_client.delete(file_path)
            for dir_path in ordered_dirs:
                await file_client.delete(dir_path)

    @staticmethod
    async def _finish_rename(
        config_id: int,
        staged: list[tuple[str, str, CopyResult]],
        outcome: TransactionOutcome,
        primary_error: BaseException | None,
    ) -> None:
        # 父目录先复制，清理时先处理文件和子目录。路径仅用于待核定位。
        for source, target, (rollback, retire) in reversed(staged):
            if outcome is TransactionOutcome.UNKNOWN:
                logger.warning(
                    "改名两端保留待核：config_id={}，source_sha256={}，target_sha256={}，reason=transaction_uncertain",
                    config_id,
                    hashlib.sha256(source.encode()).hexdigest(),
                    hashlib.sha256(target.encode()).hexdigest(),
                )
                continue
            committed = outcome is TransactionOutcome.COMMITTED
            cleanup_error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                retire if committed else rollback,
                "退役改名源对象" if committed else "撤销改名目标对象",
            )
            if cleanup_error is not None:
                logger.warning(
                    "改名对象保留待核：config_id={}，path_sha256={}，outcome={}，reason=cleanup_failed",
                    config_id,
                    hashlib.sha256((source if committed else target).encode()).hexdigest(),
                    outcome.value,
                )
            if cancellation is not None:
                raise cancellation from primary_error
            if cleanup_error is not None and primary_error is None:
                raise ServiceException(
                    ErrorCodeConstants.FILE_RENAME_SOURCE_PENDING
                ) from cleanup_error

    @override
    async def rename_object(self, config_id: int, old_key: str, new_name: str) -> None:
        """重命名已登记的文件或目录：先预检归属与长度，再锁配置排他复制并提交登记，最后退役源对象。"""
        if not isinstance(new_name, str) or not new_name.strip():
            raise ValueError("新名称不能为空")
        normalized_old_key = AbstractFileClient.key(old_key)
        is_dir = normalized_old_key.endswith("/")
        raw_new_key = FileUtils.rename_storage_key(normalized_old_key, new_name)
        normalized_new_key = AbstractFileClient.key(raw_new_key)
        if normalized_new_key.endswith("/") != is_dir:
            raise ValueError("文件路径必须是存储根目录内的相对路径")
        if self.database.in_transaction():
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT, msg="文件改名不能在外层事务中执行"
            )
        if normalized_old_key == normalized_new_key:
            return
        if is_dir and normalized_new_key.startswith(normalized_old_key):
            raise ValueError("目标不能位于源目录内")

        async with self._lease_file_client(config_id) as file_client:
            if isinstance(file_client, (FtpFileClient, SftpFileClient)):
                raise ServiceException(
                    GlobalErrorCodeConstants.NOT_IMPLEMENTED,
                    msg="当前存储不支持按对象身份清理，拒绝重命名操作",
                    message_key="infra.file.rename_unsupported",
                )

            staged: list[tuple[str, str, CopyResult]] = []
            registration_complete = False

            async def stage(source: str, target: str) -> None:
                try:
                    receipt = await file_client.copy_if_absent(source, target)
                except NotImplementedError as error:
                    raise ServiceException(
                        GlobalErrorCodeConstants.NOT_IMPLEMENTED,
                        msg="无法确认排他复制或按身份清理，保留待核",
                        message_key="infra.file.copy_pending",
                    ) from error
                if receipt is None:
                    logger.warning(
                        "改名目标保留待核：config_id={}，path_sha256={}，reason=no_object_identity",
                        config_id,
                        hashlib.sha256(target.encode()).hexdigest(),
                    )
                    raise ServiceException(
                        GlobalErrorCodeConstants.NOT_IMPLEMENTED,
                        msg="复制缺少归属凭据，保留待核",
                        message_key="infra.file.ownership_pending",
                    )
                staged.append((source, target, receipt))

            try:
                async with self.database.transaction() as session:
                    await self._lock_config_row(session, config_id)
                    expected_public_prefix = file_client.public_url_prefix()
                    rename_plan: list[tuple[FileDO, str, str, str, str]] = []
                    if is_dir:
                        tree_files, tree_dirs = await self._collect_directory_tree(
                            file_client, normalized_old_key
                        )
                        db_files = await self.file_mapper.select_by_config_and_prefix(
                            config_id, normalized_old_key
                        )
                        registered_map = self._index_unique_registrations(db_files)
                        if not registered_map:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                normalized_old_key,
                                msg="目录下不存在当前配置已登记的文件: {}",
                                message_key="infra.file.directory_unregistered",
                            )
                        unregistered = [item for item in tree_files if item not in registered_map]
                        if unregistered:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                unregistered[0],
                                msg="目录包含未登记或不属于当前配置的对象: {}",
                                message_key="infra.file.unregistered_object",
                            )
                        existing_dest_rows = await self.file_mapper.select_by_config_and_prefix(
                            config_id, normalized_new_key
                        )
                        if existing_dest_rows:
                            raise FileExistsError(normalized_new_key)

                        for old_path, row in sorted(registered_map.items()):
                            target_storage_path = AbstractFileClient.key(
                                normalized_new_key + old_path[len(normalized_old_key) :]
                            )
                            target_path = os.path.basename(target_storage_path.rstrip("/"))
                            target_url = self._renamed_file_url(
                                row,
                                target_storage_path,
                                expected_public_prefix=expected_public_prefix,
                            )
                            self._validate_renamed_metadata_lengths(
                                storage_path=target_storage_path,
                                path=target_path,
                                name=row.name,
                                url=target_url,
                                is_db_storage=isinstance(file_client, DBFileClient),
                            )
                            rename_plan.append(
                                (row, old_path, target_storage_path, target_path, target_url)
                            )
                    else:
                        db_file = await self.file_mapper.select_by_storage_path(
                            config_id, normalized_old_key
                        )
                        if db_file is None:
                            raise ServiceException(
                                ErrorCodeConstants.FILE_NOT_EXISTS,
                                normalized_old_key,
                                msg="文件未登记或不属于当前配置: {}",
                                message_key="infra.file.unregistered_file",
                            )
                        existing_dest = await self.file_mapper.select_by_storage_path(
                            config_id, normalized_new_key
                        )
                        if existing_dest is not None:
                            raise FileExistsError(normalized_new_key)
                        target_path = os.path.basename(normalized_new_key)
                        target_url = self._renamed_file_url(
                            db_file,
                            normalized_new_key,
                            expected_public_prefix=expected_public_prefix,
                        )
                        self._validate_renamed_metadata_lengths(
                            storage_path=normalized_new_key,
                            path=target_path,
                            name=new_name,
                            url=target_url,
                            is_db_storage=isinstance(file_client, DBFileClient),
                        )
                        rename_plan.append(
                            (
                                db_file,
                                db_file.storage_path,
                                normalized_new_key,
                                target_path,
                                target_url,
                            )
                        )

                    if isinstance(file_client, DBFileClient):
                        await file_client.rename(normalized_old_key, normalized_new_key)
                    else:
                        if is_dir and isinstance(file_client, S3FileClient):
                            dest_listing = await file_client.list_objects(
                                prefix=normalized_new_key, delimiter=""
                            )
                            (
                                dest_files,
                                dest_dirs,
                                dest_truncated,
                                _,
                            ) = self._unpack_list_objects_result(dest_listing)
                            if dest_files or dest_dirs or dest_truncated:
                                raise FileExistsError(normalized_new_key)
                        if is_dir and isinstance(file_client, (LocalFileClient, S3FileClient)):
                            for src_dir in reversed(tree_dirs):
                                dst_dir = AbstractFileClient.key(
                                    normalized_new_key + src_dir[len(normalized_old_key) :]
                                )
                                try:
                                    await stage(src_dir, dst_dir)
                                except FileNotFoundError:
                                    # S3 公共前缀可以没有对应的目录标记对象。
                                    if not isinstance(file_client, S3FileClient):
                                        raise
                        physical_set = set(tree_files) if is_dir else set()
                        for _, old_path, target_storage_path, _, _ in rename_plan:
                            if is_dir and old_path not in physical_set:
                                raise FileNotFoundError(old_path)
                            await stage(old_path, target_storage_path)

                    for row, _, target_storage_path, target_path, target_url in rename_plan:
                        row.url = target_url
                        row.storage_path = target_storage_path
                        row.path = target_path
                        if not is_dir:
                            row.name = new_name
                        await self.file_mapper.update_by_id(row)
                    registration_complete = True
            except BaseException as error:
                if staged:
                    await self._finish_rename(
                        config_id,
                        staged,
                        self._registration_outcome(error, registration_complete),
                        error,
                    )
                raise

            await self._finish_rename(config_id, staged, TransactionOutcome.COMMITTED, None)

    async def _validate_file_exists(self, file_id: int) -> FileDO:
        file_obj = await self.file_mapper.select_by_id(file_id)
        if file_obj is None:
            raise ServiceException(ErrorCodeConstants.FILE_NOT_EXISTS)
        return file_obj

    @asynccontextmanager
    async def _lease_file_client(self, config_id: int) -> AsyncIterator[FileClient]:
        """借用指定配置的文件客户端，不存在则抛出异常；操作期间防止驱逐提前关闭连接。"""
        async with self.file_config_service.lease_file_client(config_id) as file_client:
            if file_client is None:
                raise ServiceException(
                    ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS,
                    config_id,
                    msg="文件配置({})不存在",
                    message_key="infra.file.config_missing",
                )
            yield file_client

    @staticmethod
    def _validate_usage_upload(content: bytes, usage: FileUploadUsageEnum) -> str:
        """按用途校验非空、大小上限和文件内容魔数 MIME。"""
        if not content:
            raise ServiceException(ErrorCodeConstants.FILE_IS_EMPTY)
        if len(content) > usage.max_size:
            raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED)
        mime_type = FileTypeUtils.get_mime_type(content)
        if not usage.allows_mime_type(mime_type):
            raise ServiceException(ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED)
        return mime_type

    @classmethod
    async def _upload_and_resolve_url(
        cls,
        file_client: FileClient,
        *,
        actual_storage_path: str,
        content: bytes,
        file_type: str,
        visibility: FileVisibilityEnum,
    ) -> UploadResult:
        """排他创建文件，登记地址变化不影响本次创建的补偿凭据。"""
        try:
            url, rollback = await file_client.upload(
                path=actual_storage_path, content=content, file_type=file_type
            )
        except FileExistsError as error:
            raise ServiceException(ErrorCodeConstants.FILE_PATH_EXISTS) from error
        except NotImplementedError as error:
            raise ServiceException(GlobalErrorCodeConstants.NOT_IMPLEMENTED) from error
        if visibility is FileVisibilityEnum.PRIVATE:
            url = cls._build_private_file_url(file_client.get_id(), actual_storage_path)
        return url, rollback

    @staticmethod
    def _build_file_do(
        *,
        config_id: int,
        name: str,
        original_name: str,
        storage_path: str,
        url: str,
        visibility: FileVisibilityEnum,
        file_type: str,
        size: int,
    ) -> FileDO:
        """构造待入库的文件元数据对象。"""
        return FileDO(
            config_id=config_id,
            name=name,
            original_name=original_name,
            path=os.path.basename(storage_path),
            storage_path=storage_path,
            url=url,
            visibility=visibility.code,
            type=file_type,
            size=size,
        )

    @staticmethod
    def _build_private_file_url(config_id: int, storage_path: str) -> str:
        return f"/admin-api/infra/file/private/{config_id}/{quote(storage_path, safe='/')}"

    @classmethod
    def _validate_renamed_metadata_lengths(
        cls,
        *,
        storage_path: str,
        path: str,
        name: str,
        url: str,
        is_db_storage: bool,
    ) -> None:
        max_storage_path = (
            cls.MAX_DB_STORAGE_PATH_LENGTH if is_db_storage else cls.MAX_STORAGE_PATH_LENGTH
        )
        if (
            len(storage_path) > max_storage_path
            or len(path) > FileUtils.FILE_NAME_MAX_LENGTH
            or len(name) > FileUtils.FILE_NAME_MAX_LENGTH
            or len(url) > FileUtils.MAX_URL_LENGTH
        ):
            raise IllegalArgumentException(
                msg="重命名后的文件路径、名称或访问地址超过长度上限",
                message_key="infra.file.rename_length",
            )

    @classmethod
    def _renamed_file_url(
        cls,
        file_obj: FileDO,
        storage_path: str,
        *,
        expected_public_prefix: str,
    ) -> str:
        if file_obj.visibility == FileVisibilityEnum.PRIVATE.code:
            return cls._build_private_file_url(file_obj.config_id, storage_path)
        encoded_old = quote(file_obj.storage_path, safe="/")
        encoded_new = quote(storage_path, safe="/")
        if file_obj.url != expected_public_prefix + encoded_old:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="文件登记访问地址与存储路径不一致",
                message_key="infra.file.registration_mismatch",
            )
        return expected_public_prefix + encoded_new
