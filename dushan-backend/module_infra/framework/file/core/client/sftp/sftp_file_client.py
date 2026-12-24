import hashlib
import stat
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
from pathlib import PurePosixPath

import asyncssh
from loguru import logger

from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient
from module_infra.framework.file.core.client.sftp.sftp_file_client_config import (
    SftpFileClientConfig,
)


class SftpFileClient(AbstractFileClient):
    _COPY_CHUNK_SIZE: int = 1024 * 1024

    def __init__(self, identifier, config):
        super().__init__(identifier, config)
        self.base: PurePosixPath | None = None
        self._known_hosts: asyncssh.SSHKnownHosts | None = None

    async def do_init(self):
        self.base = PurePosixPath(self.config.base_path)
        self._known_hosts = SftpFileClientConfig.parse_known_hosts(self.config.known_hosts)

    def _require_initialized(self) -> tuple[PurePosixPath, asyncssh.SSHKnownHosts]:
        if self.base is None or self._known_hosts is None:
            raise RuntimeError("SFTP 文件客户端尚未初始化")
        return self.base, self._known_hosts

    @asynccontextmanager
    async def _client(self):
        _, known_hosts = self._require_initialized()
        async with asyncssh.connect(
            self.config.host,
            port=self.config.port,
            username=self.config.username,
            password=self.config.password,
            known_hosts=known_hosts,
            client_keys=[],
            agent_path=None,
            config=[],
            connect_timeout=10,
        ) as connection:
            async with connection.start_sftp_client() as client:
                yield client

    def _path(self, path):
        base, _ = self._require_initialized()
        return str(base / self.key(path))

    async def upload(self, path, content, file_type=None):
        target = self._path(path)
        async with self._client() as client, AsyncExitStack() as stack:
            await client.makedirs(str(PurePosixPath(target).parent), exist_ok=True)
            try:
                if path.endswith("/"):
                    await client.mkdir(target)
                else:
                    stream = await stack.enter_async_context(client.open(target, "xb"))
            except asyncssh.SFTPFileAlreadyExists as error:
                raise FileExistsError(path) from error
            except asyncssh.SFTPFailure as error:
                if await client.exists(target):
                    raise FileExistsError(path) from error
                raise
            if not path.endswith("/"):
                await stream.write(content)
        return self.format_file_url(self.config.domain, self.key(path)), None

    async def get_content(self, path):
        async with self._client() as client:
            async with client.open(self._path(path), "rb") as stream:
                return await stream.read()

    async def delete(self, path):
        async with self._client() as client:
            if path.endswith("/"):
                await client.rmdir(self._path(path))
            else:
                await client.remove(self._path(path))

    async def list_objects(self, prefix="", delimiter="/", marker=None, max_keys=1000):
        self._validate_list_page_args(marker, max_keys)
        files, directories = [], []
        async with self._client() as client:
            for item in await client.readdir(self._path(prefix) if prefix else str(self.base)):
                if item.filename in {".", ".."}:
                    continue
                key = (self.key(prefix).rstrip("/") + "/" if prefix else "") + item.filename
                if stat.S_ISDIR(item.attrs.permissions):
                    directories.append({"prefix": key + "/", "name": item.filename})
                elif stat.S_ISREG(item.attrs.permissions):
                    files.append(
                        {
                            "key": key,
                            "name": item.filename,
                            "size": item.attrs.size,
                            "lastModified": datetime.fromtimestamp(
                                item.attrs.mtime, timezone.utc
                            ).isoformat(),
                        }
                    )
        return self._paginate_listing(files, directories, marker=marker, max_keys=max_keys)

    async def copy_if_absent(self, source_key: str, target_key: str) -> None:
        source_norm = self.key(source_key)
        target_norm = self.key(target_key)
        if source_norm == target_norm:
            raise ValueError("目标不能与源对象相同")
        if source_norm.endswith("/") != target_norm.endswith("/"):
            raise ValueError("源对象与目标对象类型不一致")
        source = self._path(source_norm)
        target = self._path(target_norm)
        async with self._client() as client:
            if source_norm.endswith("/"):
                try:
                    source_attrs = await client.stat(source)
                except asyncssh.SFTPNoSuchFile as error:
                    raise FileNotFoundError(source_norm) from error
                if source_attrs.permissions is None or not stat.S_ISDIR(source_attrs.permissions):
                    raise FileNotFoundError(source_norm)
                await client.makedirs(str(PurePosixPath(target).parent), exist_ok=True)
                try:
                    await client.mkdir(target)
                except asyncssh.SFTPFileAlreadyExists as error:
                    raise FileExistsError(target_norm) from error
                except asyncssh.SFTPFailure as error:
                    if await client.exists(target):
                        raise FileExistsError(target_norm) from error
                    raise
                return
            await client.makedirs(str(PurePosixPath(target).parent), exist_ok=True)
            created = False
            try:
                try:
                    src_ctx = client.open(source, "rb")
                    src_stream = await src_ctx.__aenter__()
                except asyncssh.SFTPNoSuchFile as error:
                    raise FileNotFoundError(source_norm) from error
                try:
                    try:
                        dst_ctx = client.open(target, "xb")
                        dst_stream = await dst_ctx.__aenter__()
                    except asyncssh.SFTPFileAlreadyExists as error:
                        raise FileExistsError(target_norm) from error
                    except asyncssh.SFTPFailure as error:
                        if await client.exists(target):
                            raise FileExistsError(target_norm) from error
                        raise
                    created = True
                    try:
                        while True:
                            chunk = await src_stream.read(self._COPY_CHUNK_SIZE)
                            if not chunk:
                                break
                            await dst_stream.write(chunk)
                    finally:
                        await dst_ctx.__aexit__(None, None, None)
                finally:
                    await src_ctx.__aexit__(None, None, None)
            except BaseException:
                if created:
                    logger.warning(
                        "SFTP 复制中断，保留待核：config_id={}，path_sha256={}，reason=no_object_identity",
                        self._id,
                        hashlib.sha256(target_norm.encode()).hexdigest(),
                    )
                raise

    async def rename(self, old_key, new_key):
        async with self._client() as client:
            target = self._path(new_key)
            if await client.exists(target):
                raise FileExistsError(new_key)
            await client.makedirs(str(PurePosixPath(target).parent), exist_ok=True)
            await client.rename(self._path(old_key), target)
