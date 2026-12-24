import ast
import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module_infra.service.server import server_service_impl as server_module
from module_infra.service.server.server_service_impl import ServerServiceImpl

pytestmark = pytest.mark.unit


@pytest.fixture
def server_probes(monkeypatch):
    """提供确定的系统探测结果，不访问外部资源。"""
    monkeypatch.setattr(
        server_module.psutil,
        "cpu_times_percent",
        Mock(return_value=SimpleNamespace(user=25, system=5, idle=70)),
    )
    monkeypatch.setattr(server_module.psutil, "cpu_count", Mock(return_value=8))
    monkeypatch.setattr(
        server_module.psutil,
        "virtual_memory",
        Mock(
            return_value=SimpleNamespace(
                total=8192, used=2048, free=4096, available=4096, percent=25
            )
        ),
    )
    monkeypatch.setattr(ServerServiceImpl, "_primary_ipv4", Mock(return_value="127.0.0.1"))
    monkeypatch.setattr(server_module.platform, "node", Mock(return_value="test-host"))
    monkeypatch.setattr(server_module.platform, "machine", Mock(return_value="x86_64"))
    monkeypatch.setattr(server_module.platform, "platform", Mock(return_value="test-os"))
    monkeypatch.setattr(server_module.platform, "python_version", Mock(return_value="3.12.0"))
    process = SimpleNamespace(
        memory_info=Mock(return_value=SimpleNamespace(rss=1024)),
        create_time=Mock(return_value=0),
        name=Mock(return_value="python"),
        exe=Mock(return_value="python.exe"),
    )
    monkeypatch.setattr(server_module.psutil, "Process", Mock(return_value=process))
    monkeypatch.setattr(server_module.time, "time", Mock(return_value=90060))
    monkeypatch.setattr(ServerServiceImpl, "_disk_partitions", Mock(return_value=[]))
    return ServerServiceImpl()


async def test_monitor_preserves_response_and_skips_unavailable_disks(server_probes, monkeypatch):
    """系统详情保留 JSON 字段、展示值和不可访问磁盘的跳过语义。"""
    partitions = [
        SimpleNamespace(device=device, mountpoint=device, fstype="ntfs")
        for device in ("blocked", "missing", "invalid", "C:\\")
    ]
    monkeypatch.setattr(ServerServiceImpl, "_disk_partitions", Mock(return_value=partitions))
    disk_usage = Mock(
        side_effect=[
            PermissionError(),
            FileNotFoundError(),
            SystemError(),
            SimpleNamespace(total=8192, used=2048, free=6144, percent=25),
        ]
    )
    monkeypatch.setattr(server_module.psutil, "disk_usage", disk_usage)

    result = await server_probes.get_server_list()

    assert result.model_dump(mode="json", by_alias=True) == {
        "cpu": {"cpuNum": 8, "used": 25.0, "sys": 5.0, "free": 70.0},
        "mem": {"total": "8.0KB", "used": "2.0KB", "free": "4.0KB", "usage": 25.0},
        "sys": {
            "computerIp": "127.0.0.1",
            "computerName": "test-host",
            "osArch": "x86_64",
            "osName": "test-os",
            "userDir": server_module.os.path.abspath(server_module.os.getcwd()),
        },
        "py": {
            "total": "4.0KB",
            "used": "1.0KB",
            "free": "3.0KB",
            "usage": 25.0,
            "name": "python",
            "version": "3.12.0",
            "startTime": "1970-01-01T00:00:00+00:00",
            "runTime": "1天1小时1分钟",
            "home": "python.exe",
        },
        "sysFiles": [
            {
                "dirName": "C:\\",
                "sysTypeName": "ntfs",
                "typeName": "本地固定磁盘（C:）",
                "total": "8.0KB",
                "used": "2.0KB",
                "free": "6.0KB",
                "usage": "25%",
            }
        ],
    }
    assert disk_usage.call_count == 4


async def test_start_time_is_utc_and_does_not_use_server_local_timezone(server_probes, monkeypatch):
    """进程启动时刻携带 UTC 偏移，不经过服务器本地时区格式化。"""
    localtime = Mock(side_effect=AssertionError("不得读取服务器本地时间"))
    monkeypatch.setattr(server_module.time, "localtime", localtime)
    result = await server_probes.get_server_list()
    assert result.py.start_time == "1970-01-01T00:00:00+00:00"
    localtime.assert_not_called()


async def test_blocking_probe_leaves_event_loop_responsive(server_probes, monkeypatch):
    """IP 采集等待期间，事件循环仍可运行其他回调。"""
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    probe_started = asyncio.Event()
    release_probe = threading.Event()

    def resolve_primary_ip():
        """等待事件循环放行，以检测同步探测是否阻塞了请求线程。"""
        assert threading.get_ident() != loop_thread
        loop.call_soon_threadsafe(probe_started.set)
        assert release_probe.wait(timeout=2)
        return "127.0.0.1"

    monkeypatch.setattr(ServerServiceImpl, "_primary_ipv4", resolve_primary_ip)
    collection = asyncio.create_task(server_probes.get_server_list())
    try:
        await asyncio.wait_for(probe_started.wait(), timeout=2)
        assert not collection.done()
        loop.call_soon(release_probe.set)
        result = await asyncio.wait_for(collection, timeout=2)
        assert result.sys.computer_ip == "127.0.0.1"
    finally:
        release_probe.set()
        await asyncio.gather(collection, return_exceptions=True)


async def test_usage_and_monitor_share_cpu_sampling_thread(server_probes, monkeypatch):
    """轻量用量和完整监控连续采样使用同一线程的 CPU 基线。"""
    samples = {}
    loop_thread = threading.get_ident()

    def sample_cpu():
        """模拟 psutil 按线程保存的 CPU 增量采样。"""
        thread = threading.get_ident()
        previous = samples.get(thread, 0)
        samples[thread] = previous + 1
        return SimpleNamespace(user=previous * 10, system=5, idle=95 - previous * 10)

    monkeypatch.setattr(server_module.psutil, "cpu_times_percent", sample_cpu)

    first = await server_probes.get_server_usage()
    monitor = await server_probes.get_server_list()
    last = await server_probes.get_server_usage()

    assert [first.cpu.used, monitor.cpu.used, last.cpu.used] == [0, 10, 20]
    assert [first.cpu.cpu_num, monitor.cpu.cpu_num, last.cpu.cpu_num] == [None, 8, None]
    assert samples == {loop_thread: 3}


def test_disk_partitions_windows_lists_only_fixed_drives_without_psutil(monkeypatch):
    """Windows 分支只列本地固定盘，不调用 psutil 的分区枚举。"""
    monkeypatch.setattr(server_module.sys, "platform", "win32")
    monkeypatch.setattr(
        server_module.os,
        "listdrives",
        Mock(return_value=["C:\\", "D:\\", "X:\\"]),
        raising=False,
    )
    drive_type = Mock(side_effect=lambda drive: 4 if drive == "X:\\" else 3)
    filesystem_name = Mock(side_effect=lambda drive: None if drive == "D:\\" else "NTFS")
    psutil_partitions = Mock(
        side_effect=AssertionError("Windows 上不得调用 psutil.disk_partitions")
    )
    monkeypatch.setattr(ServerServiceImpl, "_drive_type", drive_type)
    monkeypatch.setattr(ServerServiceImpl, "_filesystem_name", filesystem_name)
    monkeypatch.setattr(server_module.psutil, "disk_partitions", psutil_partitions)

    result = ServerServiceImpl._disk_partitions()

    assert [(p.device, p.mountpoint, p.fstype) for p in result] == [("C:\\", "C:\\", "NTFS")]
    assert [call.args[0] for call in filesystem_name.call_args_list] == ["C:\\", "D:\\"]
    psutil_partitions.assert_not_called()


def test_disk_partitions_non_windows_delegates_to_psutil(monkeypatch):
    """非 Windows 分支原样返回 psutil.disk_partitions() 的结果。"""
    expected = [SimpleNamespace(device="/dev/sda1", mountpoint="/", fstype="ext4")]
    psutil_partitions = Mock(return_value=expected)
    monkeypatch.setattr(server_module.sys, "platform", "linux")
    monkeypatch.setattr(server_module.psutil, "disk_partitions", psutil_partitions)

    result = ServerServiceImpl._disk_partitions()

    assert result is expected
    psutil_partitions.assert_called_once_with()


def test_primary_ipv4_returns_routed_source_address_without_sending(monkeypatch):
    """_primary_ipv4 通过 UDP 选路返回源地址，不发送任何数据包。"""
    created = []
    connected = []
    closed = []

    class FakeSocket:
        def __init__(self, family, sock_type):
            created.append((family, sock_type))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

        def connect(self, address):
            connected.append(address)

        def getsockname(self):
            return ("10.20.30.40", 54321)

        def send(self, *args, **kwargs):
            raise AssertionError("不得调用 send")

        def sendall(self, *args, **kwargs):
            raise AssertionError("不得调用 sendall")

        def sendto(self, *args, **kwargs):
            raise AssertionError("不得调用 sendto")

        def sendmsg(self, *args, **kwargs):
            raise AssertionError("不得调用 sendmsg")

    monkeypatch.setattr(server_module.socket, "socket", FakeSocket)

    assert ServerServiceImpl._primary_ipv4() == "10.20.30.40"
    assert created == [(server_module.socket.AF_INET, server_module.socket.SOCK_DGRAM)]
    assert connected == [("192.0.2.1", 9)]
    assert closed == [True]


def test_primary_ipv4_returns_empty_string_on_oserror_without_gethostbyname(monkeypatch):
    """无可用路由导致 connect 失败时返回空字符串，不回退到 gethostbyname。"""
    closed = []

    class FailingSocket:
        def __init__(self, family, sock_type):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

        def connect(self, address):
            raise OSError("network unreachable")

    gethostbyname = Mock(side_effect=AssertionError("不得回退到 socket.gethostbyname"))
    monkeypatch.setattr(server_module.socket, "socket", FailingSocket)
    monkeypatch.setattr(server_module.socket, "gethostbyname", gethostbyname)

    assert ServerServiceImpl._primary_ipv4() == ""
    assert closed == [True]
    gethostbyname.assert_not_called()


async def test_monitor_queries_disk_usage_by_mountpoint_for_posix_partitions(
    server_probes, monkeypatch
):
    """POSIX 分区按挂载点查询磁盘用量，避免查设备路径或跳过容器根分区。"""
    partitions = [
        SimpleNamespace(device="/dev/sda1", mountpoint="/data", fstype="ext4"),
        SimpleNamespace(device="overlay", mountpoint="/", fstype="overlay"),
    ]
    monkeypatch.setattr(ServerServiceImpl, "_disk_partitions", Mock(return_value=partitions))
    usage_by_mountpoint = {
        "/data": SimpleNamespace(
            total=200 * (1 << 30),
            used=50 * (1 << 30),
            free=150 * (1 << 30),
            percent=25,
        ),
        "/": SimpleNamespace(
            total=100 * (1 << 30),
            used=40 * (1 << 30),
            free=60 * (1 << 30),
            percent=40,
        ),
    }

    def fake_disk_usage(path: str):
        if path not in usage_by_mountpoint:
            raise FileNotFoundError(path)
        return usage_by_mountpoint[path]

    disk_usage = Mock(side_effect=fake_disk_usage)
    monkeypatch.setattr(server_module.psutil, "disk_usage", disk_usage)

    result = await server_probes.get_server_list()

    assert [call.args[0] for call in disk_usage.call_args_list] == ["/data", "/"]
    assert result.model_dump(mode="json", by_alias=True)["sysFiles"] == [
        {
            "dirName": "/dev/sda1",
            "sysTypeName": "ext4",
            "typeName": "本地固定磁盘（/data）",
            "total": "200.0GB",
            "used": "50.0GB",
            "free": "150.0GB",
            "usage": "25%",
        },
        {
            "dirName": "overlay",
            "sysTypeName": "overlay",
            "typeName": "本地固定磁盘（/）",
            "total": "100.0GB",
            "used": "40.0GB",
            "free": "60.0GB",
            "usage": "40%",
        },
    ]


def test_server_service_impl_is_single_class_without_module_functions():
    """ServerServiceImpl 保持单类无模块级函数，磁盘分区 BO 独立于 service/server/bo/。"""
    server_dir = (
        Path(__file__).resolve().parents[2]
        / "dushan-backend"
        / "module_infra"
        / "service"
        / "server"
    )
    impl_tree = ast.parse((server_dir / "server_service_impl.py").read_text(encoding="utf-8"))
    assert [node.name for node in impl_tree.body if isinstance(node, ast.ClassDef)] == [
        "ServerServiceImpl"
    ]
    assert [
        node.name
        for node in impl_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ] == []

    bo_path = server_dir / "bo" / "disk_partition_bo.py"
    assert bo_path.is_file()
    bo_tree = ast.parse(bo_path.read_text(encoding="utf-8"))
    assert [node.name for node in bo_tree.body if isinstance(node, ast.ClassDef)] == [
        "DiskPartitionBO"
    ]
    assert [
        node.name
        for node in bo_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ] == []
