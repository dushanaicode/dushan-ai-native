from __future__ import annotations

import asyncio
import ctypes
import os
import platform
import socket
import sys
import time
from datetime import UTC, datetime
from typing import Any, override

import psutil

from framework.starter_di.public import (
    service,
)
from module_infra.controller.admin.server.vo.cpu_info_vo import CpuInfoVO
from module_infra.controller.admin.server.vo.memory_info_vo import MemoryInfoVO
from module_infra.controller.admin.server.vo.py_info_vo import PyInfoVO
from module_infra.controller.admin.server.vo.server_monitor_resp_vo import ServerMonitorRespVO
from module_infra.controller.admin.server.vo.server_usage_resp_vo import ServerUsageRespVO
from module_infra.controller.admin.server.vo.sys_files_vo import SysFilesVO
from module_infra.controller.admin.server.vo.sys_info_vo import SysInfoVO
from module_infra.service.server.bo.disk_partition_bo import DiskPartitionBO
from module_infra.service.server.server_service import ServerService

_DRIVE_FIXED = 3


@service(interface=ServerService)
class ServerServiceImpl(ServerService):
    @override
    async def get_server_usage(self) -> ServerUsageRespVO:
        """在当前线程采集 CPU 与内存用量。"""
        return ServerUsageRespVO(cpu=self._get_cpu_info(), mem=self._get_mem_info())

    @override
    async def get_server_list(self) -> ServerMonitorRespVO:
        """保留当前线程的 CPU 采样基线，在线程池采集系统详情。"""
        cpu = self._get_cpu_info(include_num=True)
        mem = self._get_mem_info()
        return await asyncio.to_thread(self._collect_server_info, cpu, mem)

    def _collect_server_info(self, cpu: CpuInfoVO, mem: MemoryInfoVO) -> ServerMonitorRespVO:
        """同步采集主机、进程与磁盘详情。"""
        sys = SysInfoVO(
            computerIp=ServerServiceImpl._primary_ipv4(),
            computerName=platform.node(),
            osArch=platform.machine(),
            osName=platform.platform(),
            userDir=os.path.abspath(os.getcwd()),
        )
        process = psutil.Process(os.getpid())
        memory_info = psutil.virtual_memory()
        process_mem = process.memory_info()
        run_seconds = time.time() - process.create_time()
        days = int(run_seconds // 86400)
        hours = int(run_seconds % 86400 // 3600)
        minutes = int(run_seconds % 3600 // 60)
        py = PyInfoVO(
            name=process.name(),
            version=platform.python_version(),
            startTime=datetime.fromtimestamp(process.create_time(), UTC).isoformat(
                timespec="seconds"
            ),
            runTime=f"{days}天{hours}小时{minutes}分钟",
            home=process.exe(),
            total=self._bytes2human(memory_info.available),
            used=self._bytes2human(process_mem.rss),
            free=self._bytes2human(memory_info.available - process_mem.rss),
            usage=round(process_mem.rss / memory_info.available * 100, 2),
        )
        sys_files = []
        for partition in ServerServiceImpl._disk_partitions():
            try:
                usage = psutil.disk_usage(partition.mountpoint)
                sys_files.append(
                    SysFilesVO(
                        dirName=partition.device,
                        sysTypeName=partition.fstype,
                        typeName="本地固定磁盘（" + partition.mountpoint.replace("\\", "") + "）",
                        total=self._bytes2human(usage.total),
                        used=self._bytes2human(usage.used),
                        free=self._bytes2human(usage.free),
                        usage=f"{usage.percent}%",
                    )
                )
            except (PermissionError, FileNotFoundError, SystemError):
                continue
        return ServerMonitorRespVO(cpu=cpu, mem=mem, sys=sys, py=py, sysFiles=sys_files)

    def _get_cpu_info(self, include_num: bool = False) -> CpuInfoVO:
        """读取当前线程上次采样以来的 CPU 使用率。"""
        cpu_times = psutil.cpu_times_percent()
        kwargs = dict(used=cpu_times.user, sys=cpu_times.system, free=cpu_times.idle)
        if include_num:
            kwargs["cpuNum"] = psutil.cpu_count(logical=True)
        return CpuInfoVO(**kwargs)

    def _get_mem_info(self) -> MemoryInfoVO:
        """读取当前内存用量并转换展示单位。"""
        mem = psutil.virtual_memory()
        return MemoryInfoVO(
            total=self._bytes2human(mem.total),
            used=self._bytes2human(mem.used),
            free=self._bytes2human(mem.free),
            usage=mem.percent,
        )

    @staticmethod
    def _drive_type(drive: str) -> int:
        """调用 Windows GetDriveTypeW 读取盘符类型。"""
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_drive_type = kernel32.GetDriveTypeW
        get_drive_type.argtypes = [wintypes.LPCWSTR]
        get_drive_type.restype = wintypes.UINT
        return int(get_drive_type(drive))

    @staticmethod
    def _filesystem_name(drive: str) -> str | None:
        """调用 Windows GetVolumeInformationW 读取卷的文件系统名；不可用时返回 None。"""
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_volume_info = kernel32.GetVolumeInformationW
        get_volume_info.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        get_volume_info.restype = wintypes.BOOL
        fs_name = ctypes.create_unicode_buffer(wintypes.MAX_PATH + 1)
        if not get_volume_info(drive, None, 0, None, None, None, fs_name, len(fs_name)):
            return None
        return fs_name.value

    @staticmethod
    def _disk_partitions() -> list[Any]:
        """枚举待采集的磁盘分区。

        非 Windows 沿用 psutil.disk_partitions()。
        Windows 上 psutil 为找卷挂载点会逐盘调用 FindFirstVolumeMountPointW，
        目录链接多的盘会满负荷扫描几十秒且一直占着 GIL，导致整个后端失去响应；
        此处直接用盘符枚举本地固定盘（DRIVE_FIXED），不枚举卷挂载点，也不碰网络盘，
        避免等待 SMB 超时。
        """
        if sys.platform != "win32":
            return psutil.disk_partitions()

        partitions: list[DiskPartitionBO] = []
        for drive in os.listdrives():
            if ServerServiceImpl._drive_type(drive) != _DRIVE_FIXED:
                continue
            fstype = ServerServiceImpl._filesystem_name(drive)
            if fstype is None:
                continue
            partitions.append(DiskPartitionBO(device=drive, mountpoint=drive, fstype=fstype))
        return partitions

    @staticmethod
    def _primary_ipv4() -> str:
        """读取本机对外通信实际选用的 IPv4 源地址。

        按主机名反查在多网卡机器上可能拿到虚拟网卡或未连通网卡的地址；
        这里通过 UDP 套接字对 RFC 5737 文档地址（192.0.2.1）选路，读取系统对外通信实际选用的源地址，
        UDP connect 不发送任何数据包，无可用路由时返回空字符串。
        """
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            try:
                sock.connect(("192.0.2.1", 9))
            except OSError:
                return ""
            return str(sock.getsockname()[0])

    @staticmethod
    def _bytes2human(n: int) -> str:
        """将字节数转换为人类可读格式"""
        symbols = ("B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB")
        prefix = {}
        for i, s in enumerate(symbols[1:]):
            prefix[s] = 1 << (i + 1) * 10
        for symbol in reversed(symbols[1:]):
            if n >= prefix[symbol]:
                value = float(n) / prefix[symbol]
                return f"{value:.1f}{symbol}"
        return f"{n:.1f}{symbols[0]}"
