from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

import pytest

from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    ResourceOwnershipError,
    build_isolated_database_name,
    load_system_resources,
    owned_mysql_database,
    owned_redis_database,
    quote_database_identifier,
    verify_live_redis,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_RESOURCES_PS1 = REPO_ROOT / "dushan-test/tools/test-resources/test-resources.ps1"
MULTIDB_RESOURCES_PS1 = REPO_ROOT / "dushan-test/tools/test-resources/multidb-resources.ps1"
RESOURCE_COMMON_PS1 = REPO_ROOT / "dushan-test/tools/test-resources/resource-common.ps1"
FORBIDDEN_PORTS = frozenset({3306, 33171, 33181, 6379, 6381, 6391, 6392, 48181, 48281, 5871, 5872})


def _find_free_loopback_port(exclude: set[int] | None = None) -> int:
    blocked = set(FORBIDDEN_PORTS)
    if exclude is not None:
        blocked.update(exclude)
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in blocked:
            return port
    raise RuntimeError("无法分配空闲回环测试端口")


def _is_port_free(port: int) -> bool:
    if port in FORBIDDEN_PORTS:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _create_fake_repo(tmp_path: Path) -> Path:
    fake_repo = tmp_path / "repo"
    scripts_dir = fake_repo / "dushan-test/tools/test-resources"
    scripts_dir.mkdir(parents=True)
    shutil.copy2(RESOURCE_COMMON_PS1, scripts_dir / "resource-common.ps1")
    shutil.copy2(TEST_RESOURCES_PS1, scripts_dir / "test-resources.ps1")
    shutil.copy2(MULTIDB_RESOURCES_PS1, scripts_dir / "multidb-resources.ps1")
    (fake_repo / "Temp").mkdir(parents=True)
    return fake_repo


_PS_PARAM_RE = re.compile(r"^-[A-Za-z][A-Za-z0-9_]*$")


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _format_ps_args(args: Sequence[str | Sequence[str]]) -> str:
    tokens: list[str] = []
    expect_value = False
    for item in args:
        if isinstance(item, str):
            if not expect_value and _PS_PARAM_RE.fullmatch(item) is not None:
                tokens.append(item)
                expect_value = True
            else:
                tokens.append(_ps_quote(item))
                expect_value = False
        else:
            tokens.append("@(" + ", ".join(_ps_quote(str(part)) for part in item) + ")")
            expect_value = False
    return " ".join(tokens)


def _run_ps1(
    script: Path,
    args: Sequence[str | Sequence[str]],
    env: dict[str, str],
    cwd: Path,
    *,
    timeout: int = 60,
) -> subprocess.CompletedProcess:
    formatted_args = _format_ps_args(args)
    invocation = f"& {_ps_quote(str(script))}" + (f" {formatted_args}" if formatted_args else "")
    command = (
        "$utf8 = [System.Text.UTF8Encoding]::new($false); "
        "[Console]::OutputEncoding = $utf8; "
        "$OutputEncoding = $utf8; "
        "$ErrorActionPreference = 'Stop'; "
        f"{invocation}; "
        "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }"
    )
    return subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=timeout,
    )


def _compile_csharp_exe(source: str, output_exe: Path, work_dir: Path) -> None:
    cs_file = work_dir / f"{output_exe.stem}.cs"
    cs_file.write_text(source, encoding="utf-8")
    ps_script = (
        "$ErrorActionPreference = 'Stop'\n"
        f"$code = [System.IO.File]::ReadAllText({_ps_quote(str(cs_file))}, [System.Text.Encoding]::UTF8)\n"
        f"Add-Type -TypeDefinition $code -OutputAssembly {_ps_quote(str(output_exe))} "
        "-OutputType ConsoleApplication -ReferencedAssemblies @('System.dll', 'System.Core.dll')\n"
    )
    ps_file = work_dir / f"compile_{output_exe.stem}.ps1"
    ps_file.write_text(ps_script, encoding="utf-8")
    env = dict(os.environ, TEMP=str(work_dir), TMP=str(work_dir), TMPDIR=str(work_dir))
    result = _run_ps1(ps_file, [], env, work_dir, timeout=60)
    assert result.returncode == 0, f"编译测试替身失败：{result.stdout}\n{result.stderr}"


def _build_fake_resource_binaries(bin_dir: Path, work_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)

    mysqld_cs = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

public static class Program {
    public static int Main(string[] args) {
        bool initOnly = false;
        string datadir = "";
        string pidFile = "";
        int port = 0;
        foreach (string arg in args) {
            if (arg == "--initialize-insecure") initOnly = true;
            else if (arg.StartsWith("--datadir=")) datadir = arg.Substring("--datadir=".Length);
            else if (arg.StartsWith("--pid-file=")) pidFile = arg.Substring("--pid-file=".Length);
            else if (arg.StartsWith("--port=")) port = int.Parse(arg.Substring("--port=".Length));
        }
        if (initOnly) {
            Directory.CreateDirectory(datadir);
            File.WriteAllText(Path.Combine(datadir, "mysql.ibd"), "stub-ibd");
            File.WriteAllText(Path.Combine(datadir, "server-uuid.txt"), Guid.NewGuid().ToString());
            return 0;
        }
        string uuidPath = Path.Combine(datadir, "server-uuid.txt");
        string uuid = File.Exists(uuidPath) ? File.ReadAllText(uuidPath).Trim() : Guid.NewGuid().ToString();
        if (!string.IsNullOrEmpty(pidFile)) {
            Directory.CreateDirectory(Path.GetDirectoryName(pidFile));
            File.WriteAllText(pidFile, System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
        }
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        bool running = true;
        while (running) {
            using (TcpClient client = listener.AcceptTcpClient())
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                string cmd = reader.ReadLine();
                if (cmd == "PING") {
                    writer.WriteLine("ALIVE");
                } else if (cmd == "VARIABLES") {
                    writer.WriteLine("| datadir | " + datadir + "\\ |");
                    writer.WriteLine("| port | " + port + " |");
                    writer.WriteLine("| server_uuid | " + uuid + " |");
                    writer.WriteLine("| pid_file | " + pidFile + " |");
                    writer.WriteLine("END");
                } else if (cmd == "SELECT @@datadir, @@port, @@server_uuid, @@pid_file;") {
                    string log = Path.Combine(datadir, "shutdown.log");
                    File.AppendAllText(log, cmd + "\n");
                    writer.WriteLine(datadir + "\\\t" + port + "\t" + uuid + "\t" + pidFile);
                    string next;
                    try {
                        next = reader.ReadLine();
                    } catch (IOException ex) {
                        // UUID 不符时脚本会终止客户端，Windows 可能重置该连接。
                        SocketException cause = ex.InnerException as SocketException;
                        if (cause == null || cause.SocketErrorCode != SocketError.ConnectionReset) throw;
                        continue;
                    }
                    if (next == "SHUTDOWN;") {
                        File.AppendAllText(log, "SHUTDOWN;\n");
                        writer.WriteLine("OK");
                        running = false;
                    }
                }
            }
        }
        listener.Stop();
        return 0;
    }
}
"""
    mysqladmin_cs = r"""
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        int port = 0;
        string cmd = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "-P" && i + 1 < args.Length) port = int.Parse(args[++i]);
            else if (args[i] == "ping" || args[i] == "variables") cmd = args[i];
        }
        bool interactive = Array.IndexOf(args, "--unbuffered") >= 0;
        if (Array.IndexOf(args, "--skip-reconnect") >= 0 && !interactive) {
            string sql = Console.In.ReadToEnd();
            string uuid = File.ReadAllText(Path.Combine("data", "server-uuid.txt")).Trim();
            string run = System.Text.RegularExpressions.Regex.Match(sql, @"VALUES \('([a-f0-9]{32})', @@server_uuid\)").Groups[1].Value;
            if (run.Length != 32 || !sql.Contains("@@server_uuid = '" + uuid + "'")
                || !sql.Contains("INSERT INTO mysql.dushan_test_run")
                || !sql.Contains("FROM dushan_test_" + run + ".dushan_test_run")) return 2;
            string row = run + "\t" + uuid + "\t" + uuid;
            Console.WriteLine(row);
            if (Environment.GetEnvironmentVariable("STUB_DUPLICATE") == "1") Console.WriteLine(row);
            return 0;
        }
        try {
            using (TcpClient client = new TcpClient("127.0.0.1", port))
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                if (interactive) {
                    if (Array.IndexOf(args, "--skip-reconnect") < 0) return 2;
                    writer.WriteLine(Console.ReadLine());
                    Console.WriteLine(reader.ReadLine());
                    Console.Out.Flush();
                    if (Console.ReadLine() != "SHUTDOWN;") return 2;
                    writer.WriteLine("SHUTDOWN;");
                    return reader.ReadLine() == "OK" ? 0 : 1;
                }
                writer.WriteLine(cmd.ToUpperInvariant());
                if (cmd == "ping") {
                    string reply = reader.ReadLine();
                    if (reply == "ALIVE") { Console.WriteLine("mysqld is alive"); return 0; }
                    return 1;
                }
                if (cmd == "variables") {
                    string line;
                    while ((line = reader.ReadLine()) != null && line != "END") {
                        Console.WriteLine(line);
                    }
                    return 0;
                }
            }
        } catch (Exception ex) {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
        return 1;
    }
}
"""
    redis_server_cs = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        if (Environment.GetEnvironmentVariable("STUB_REDIS_CRASH") == "1") {
            return 42;
        }
        string confPath = args.Length > 0 ? args[0] : "";
        int port = 0;
        string dir = "";
        foreach (string rawLine in File.ReadAllLines(confPath)) {
            string line = rawLine.Trim();
            if (line.StartsWith("port ")) port = int.Parse(line.Substring(5).Trim());
            else if (line.StartsWith("dir ")) dir = line.Substring(4).Trim().Trim('"');
        }
        string runId = Guid.NewGuid().ToString("N") + "01234567";
        string reportedDir = dir;
        if (Environment.GetEnvironmentVariable("STUB_REDIS_CYGDRIVE") == "1" && dir.Length >= 2 && dir[1] == ':') {
            reportedDir = "/cygdrive/" + char.ToLowerInvariant(dir[0]) + dir.Substring(2).Replace('\\', '/');
        }
        int pid = System.Diagnostics.Process.GetCurrentProcess().Id;
        string serverPidEnv = Environment.GetEnvironmentVariable("STUB_REDIS_SERVER_PID");
        if (!string.IsNullOrWhiteSpace(serverPidEnv)) {
            pid = int.Parse(serverPidEnv.Trim());
        }
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        while (true) {
            using (TcpClient client = listener.AcceptTcpClient())
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                string cmd = reader.ReadLine();
                if (cmd == "PING") {
                    writer.WriteLine("PONG");
                } else if (cmd == "CONFIG GET dir") {
                    writer.WriteLine("dir");
                    writer.WriteLine(reportedDir);
                    writer.WriteLine("END");
                } else if (cmd == "INFO server") {
                    writer.WriteLine("run_id:" + runId);
                    writer.WriteLine("process_id:" + pid);
                    writer.WriteLine("tcp_port:" + port);
                    writer.WriteLine("END");
                }
            }
        }
    }
}
"""
    redis_cli_cs = r"""
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        int port = 0;
        string cmd = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "-p" && i + 1 < args.Length) port = int.Parse(args[++i]);
            else if (args[i] == "PING") { cmd = "PING"; break; }
            else if (args[i] == "CONFIG" && i + 2 < args.Length) { cmd = "CONFIG GET dir"; break; }
            else if (args[i] == "INFO" && i + 1 < args.Length) { cmd = "INFO server"; break; }
        }
        try {
            using (TcpClient client = new TcpClient("127.0.0.1", port))
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                writer.WriteLine(cmd);
                if (cmd == "PING") {
                    Console.WriteLine(reader.ReadLine());
                    return 0;
                }
                string line;
                while ((line = reader.ReadLine()) != null && line != "END") {
                    Console.WriteLine(line);
                }
                return 0;
            }
        } catch (Exception ex) {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
    }
}
"""
    _compile_csharp_exe(mysqld_cs, bin_dir / "mysqld.exe", work_dir)
    _compile_csharp_exe(mysqladmin_cs, bin_dir / "mysqladmin.exe", work_dir)
    shutil.copy2(bin_dir / "mysqladmin.exe", bin_dir / "mysql.exe")
    _compile_csharp_exe(redis_server_cs, bin_dir / "redis-server.exe", work_dir)
    _compile_csharp_exe(redis_cli_cs, bin_dir / "redis-cli.exe", work_dir)


def _build_fake_wsl_exe(bin_dir: Path, work_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    wsl_cs = r"""
using System;
using System.Collections.Generic;
using System.IO;

public static class Program {
    public static int Main(string[] args) {
        string stateDir = Environment.GetEnvironmentVariable("STUB_DOCKER_STATE_DIR");
        Directory.CreateDirectory(stateDir);
        File.AppendAllText(Path.Combine(stateDir, "invocations.log"), "call\n");
        var argvLines = new List<string> { "===CALL===" };
        foreach (string item in args) if (!item.Contains("_PASSWORD=")) argvLines.Add(item);
        argvLines.Add("===END===");
        File.AppendAllLines(Path.Combine(stateDir, "argv.log"), argvLines);

        int idx = 0;
        while (idx < args.Length && args[idx] != "systemctl" && args[idx] != "docker") idx++;
        if (idx >= args.Length) {
            Console.Error.WriteLine("missing command");
            return 1;
        }
        if (args[idx] == "systemctl") {
            Console.WriteLine("active");
            return 0;
        }
        idx++;
        if (idx + 1 < args.Length && args[idx] == "--config") idx += 2;
        if (idx >= args.Length) return 1;
        string sub = args[idx++];

        if (sub == "inspect") {
            string reference = args[args.Length - 1];
            string recordFile = FindContainerFile(stateDir, reference);
            if (recordFile == null) {
                Console.Error.WriteLine("Error: No such object: " + reference);
                return 1;
            }
            Console.WriteLine(File.ReadAllText(recordFile).Trim());
            return 0;
        }
        if (sub == "run") {
            string name = "";
            string managed = "", scopeId = "", root = "", runId = "", db = "";
            for (int i = idx; i < args.Length; i++) {
                if (args[i] == "--name" && i + 1 < args.Length) name = args[++i];
                else if (args[i] == "--label" && i + 1 < args.Length) {
                    string kv = args[++i];
                    int eq = kv.IndexOf('=');
                    string k = kv.Substring(0, eq);
                    string v = kv.Substring(eq + 1);
                    if (k == "dushan.managed") managed = v;
                    else if (k == "dushan.scope_id") scopeId = v;
                    else if (k == "dushan.resource_root") root = v;
                    else if (k == "dushan.run_id") runId = v;
                    else if (k == "dushan.database") db = v;
                }
            }
            string cid = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
            string status = Environment.GetEnvironmentVariable("STUB_CONTAINER_START_STATUS");
            if (string.IsNullOrEmpty(status)) status = "running";
            string line = string.Join("|", new[] { cid, "/" + name, status, managed, scopeId, root, runId, db });
            string tmpFile = Path.Combine(stateDir, cid + ".tmp");
            File.WriteAllText(tmpFile, line);
            File.Move(tmpFile, Path.Combine(stateDir, cid + ".container"));
            Console.WriteLine(cid);
            return 0;
        }
        if (sub == "exec") {
            string failExec = Environment.GetEnvironmentVariable("STUB_EXEC_ERROR");
            if (!string.IsNullOrEmpty(failExec)) {
                Console.Error.WriteLine(failExec);
                return 1;
            }
            if (args[idx] == "-i") {
                string sql = Console.In.ReadToEnd();
                if (!sql.Contains("pg_control_system()")) return 2;
                string[] labels = File.ReadAllText(FindContainerFile(stateDir, args[idx+1])).Split('|');
                Console.WriteLine(sql.Contains("FROM dushan_test_run")
                    ? "DUSHAN:" + labels[6] + "|123456|" + labels[0] + "|" + labels[4] + "|123456"
                    : "DUSHAN:123456");
                return 0;
            }
            Console.WriteLine("accepting connections");
            return 0;
        }
        if (sub == "rm") {
            string target = args[args.Length - 1];
            File.AppendAllText(Path.Combine(stateDir, "rm.log"), target + "\n");
            if (Environment.GetEnvironmentVariable("STUB_RM_FAIL") == "1") {
                Console.Error.WriteLine("Error response from daemon: forced rm failure");
                return 1;
            }
            if (Environment.GetEnvironmentVariable("STUB_RM_LEAVE_STALE") == "1") {
                return 0;
            }
            string recordFile = FindContainerFile(stateDir, target);
            if (recordFile != null) File.Delete(recordFile);
            return 0;
        }
        return 0;
    }

    private static string FindContainerFile(string stateDir, string reference) {
        foreach (string file in Directory.GetFiles(stateDir, "*.container")) {
            string[] parts = File.ReadAllText(file).Trim().Split('|');
            if (parts.Length < 2) continue;
            if (parts[0] == reference || parts[1].TrimStart('/') == reference) return file;
        }
        return null;
    }
}
"""
    _compile_csharp_exe(wsl_cs, bin_dir / "wsl.exe", work_dir)


def _make_manifest(
    res_root: Path,
    mysql_port: int,
    redis_port: int,
    allowed_dbs: list[int],
    *,
    cygdrive_redis: bool = False,
    redis_pid: int = 35102,
    redis_server_pid: int = 2102,
) -> Path:
    mysql_data = res_root / "mysql/data"
    redis_dir = res_root / "redis"
    lock_dir = res_root / "locks"
    for folder in (mysql_data, redis_dir, lock_dir):
        folder.mkdir(parents=True, exist_ok=True)
    redis_resolved = redis_dir.resolve()
    if cygdrive_redis and redis_resolved.drive:
        redis_raw = f"/cygdrive/{redis_resolved.drive[0].lower()}{redis_resolved.as_posix()[2:]}"
    else:
        redis_raw = str(redis_dir)
    manifest = res_root / "resources.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": "run_guard_" + uuid4().hex[:12],
                "resource_root": str(res_root),
                "lock_dir": str(lock_dir),
                "mysql_bin": str(res_root),
                "mysql_datadir": str(mysql_data),
                "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
                "mysql_port": mysql_port,
                "mysql_pid": 5101,
                "mysql_server_uuid": "uuid-expected-mysql",
                "redis_dir": redis_raw,
                "redis_dir_resolved": str(redis_resolved),
                "redis_port": redis_port,
                "redis_pid": redis_pid,
                "redis_server_pid": redis_server_pid,
                "redis_run_id": "runid-expected-redis",
                "allowed_redis_dbs": allowed_dbs,
            }
        ),
        encoding="utf-8",
    )
    return manifest


def test_python_ownership_rejects_empty_foreign_port_reuse_lock_and_prefix(monkeypatch, tmp_path):
    """覆盖空清单、异根、非法前缀、锁冲突、端口复用、失锁与建库失败：均零写零删。"""
    temp_root = tmp_path / "Temp"
    res_root = temp_root / "task-a"
    res_root.mkdir(parents=True)

    # 1. 空清单（空字符串、空文件、空对象）均拒绝。
    with pytest.raises(ResourceOwnershipError):
        load_system_resources("", repo_root=tmp_path)
    empty_file = res_root / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="为空"):
        load_system_resources(str(empty_file), repo_root=tmp_path)
    empty_obj = res_root / "empty_obj.json"
    empty_obj.write_text("{}", encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="非空对象"):
        load_system_resources(str(empty_obj), repo_root=tmp_path)

    # 2. 异根清单（在 Temp 外，或清单中 mysql_datadir 越出 resource_root）均拒绝。
    outside = tmp_path / "outside-resources.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="越出允许目录"):
        load_system_resources(str(outside), repo_root=tmp_path)

    manifest = _make_manifest(res_root, 39501, 39502, [0, 13])
    tampered = json.loads(manifest.read_text(encoding="utf-8"))
    tampered["mysql_datadir"] = str(tmp_path / "other-datadir")
    bad_datadir = res_root / "bad-datadir.json"
    bad_datadir.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="越出允许目录"):
        load_system_resources(str(bad_datadir), repo_root=tmp_path)

    # 3. 非法数据库名前缀与方言引用校验。
    for bad in ("", "9lead_", "has-dash_", "bad`tick", "a;DROP", "x" * 32, "中文_"):
        monkeypatch.setenv("DUSHAN_TEST_DATABASE_PREFIX", bad)
        with pytest.raises(ValueError):
            build_isolated_database_name("system_")
    monkeypatch.delenv("DUSHAN_TEST_DATABASE_PREFIX", raising=False)
    valid_mysql = build_isolated_database_name("system_")
    assert quote_database_identifier(valid_mysql, "mysql") == f"`{valid_mysql}`"
    assert quote_database_identifier(valid_mysql, "postgresql") == f'"{valid_mysql}"'

    # 4. 并发独占锁互斥：第二个任务在建立任何连接前即被拒。
    run_id = tampered["run_id"]
    mysql_sqls: list[str] = []
    redis_flushes: list[str] = []

    class FakeCursor:
        def __init__(self, *, server_uuid: str, fail_create: bool):
            self._uuid = server_uuid
            self._fail_create = fail_create
            self._row = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str):
            mysql_sqls.append(sql)
            if sql.startswith("SELECT @@datadir"):
                self._row = (
                    str(res_root / "mysql/data"),
                    39501,
                    self._uuid,
                    str(res_root / "mysql/mysqld.pid"),
                    run_id,
                )
            elif sql.startswith("SELECT owner_id"):
                name = sql.split("`")[1]
                stamp = hashlib.sha256(f"{run_id}:{name}".encode()).hexdigest()
                assert any(stamp in statement for statement in mysql_sqls)
                self._row = (stamp, None)
            elif sql.startswith("CREATE DATABASE") and self._fail_create:
                raise RuntimeError("create failed")

        def fetchone(self):
            row, self._row = self._row, None
            return row

    class FakeConn:
        def __init__(self, *, server_uuid: str = "uuid-expected-mysql", fail_create: bool = False):
            self._uuid = server_uuid
            self._fail_create = fail_create

        def cursor(self):
            return FakeCursor(server_uuid=self._uuid, fail_create=self._fail_create)

        def close(self):
            pass

    class FakeRedis:
        def __init__(
            self,
            *,
            run_id: str = "runid-expected-redis",
            server_pid: int = 2102,
            raw_dir: str | None = None,
        ):
            self._run_id = run_id
            self._server_pid = server_pid
            self._raw_dir = str(res_root / "redis") if raw_dir is None else raw_dir

        def config_get(self, key: str):
            return {"dir": self._raw_dir}

        def info(self, section: str):
            return {"run_id": self._run_id, "process_id": self._server_pid, "tcp_port": 39502}

        def flushdb(self):
            redis_flushes.append("flushdb")
            return True

        def close(self):
            pass

    with owned_mysql_database(
        resource_value=str(manifest),
        default_prefix="system_",
        purpose="holder_1",
        repo_root=tmp_path,
        include_redis_db=0,
        open_work_connection=False,
        connect_fn=lambda **kwargs: FakeConn(),
        redis_factory=lambda **kwargs: FakeRedis(),
    ):
        before_sql = len(mysql_sqls)
        before_flush = len(redis_flushes)
        with pytest.raises(ResourceOwnershipError, match="无法获取独占锁"):
            with owned_mysql_database(
                resource_value=str(manifest),
                default_prefix="system_",
                purpose="holder_2",
                repo_root=tmp_path,
                include_redis_db=0,
                open_work_connection=False,
                connect_fn=lambda **kwargs: FakeConn(),
                redis_factory=lambda **kwargs: FakeRedis(),
            ):
                pass
        assert len(mysql_sqls) == before_sql
        assert len(redis_flushes) == before_flush

    # 5. 中途失锁：退出时零 DROP DATABASE。
    mysql_sqls.clear()
    with pytest.raises(ResourceOwnershipError, match="独占锁"):
        with owned_mysql_database(
            resource_value=str(manifest),
            default_prefix="system_",
            purpose="lost_lock_drop",
            repo_root=tmp_path,
            include_redis_db=None,
            open_work_connection=False,
            connect_fn=lambda **kwargs: FakeConn(),
        ) as handle:
            handle.lease.mysql_lock.release()
    assert any(sql.startswith("CREATE DATABASE") for sql in mysql_sqls)
    assert all(not sql.startswith("DROP DATABASE") for sql in mysql_sqls)

    # 6. Redis 端口复用（run_id 不符）：零 FLUSHDB。
    redis_flushes.clear()
    with pytest.raises(ResourceOwnershipError, match="端口复用"):
        with owned_redis_database(
            resource_value=str(manifest),
            db=13,
            purpose="port_reuse_redis",
            repo_root=tmp_path,
            redis_factory=lambda **kwargs: FakeRedis(run_id="foreign-redis-run-id"),
        ):
            pass
    assert redis_flushes == []

    # 7. Cygwin /cygdrive/<盘符>/... 路径与独立 redis_server_pid（不同于 Win32 redis_pid）核验。
    cyg_root = temp_root / "task-cygwin"
    cyg_manifest = _make_manifest(
        cyg_root,
        39501,
        39502,
        [0, 13],
        cygdrive_redis=True,
        redis_pid=33552,
        redis_server_pid=2257,
    )
    cyg_loaded = load_system_resources(str(cyg_manifest), repo_root=tmp_path)
    assert cyg_loaded["redis_pid"] == 33552
    assert cyg_loaded["redis_server_pid"] == 2257
    assert cyg_loaded["redis_dir"].startswith("/cygdrive/")
    verify_live_redis(
        FakeRedis(server_pid=2257, raw_dir=cyg_loaded["redis_dir"]),
        cyg_loaded,
        db=0,
        repo_root=tmp_path,
    )
    with pytest.raises(ResourceOwnershipError, match="服务端 PID"):
        verify_live_redis(
            FakeRedis(server_pid=33552, raw_dir=cyg_loaded["redis_dir"]),
            cyg_loaded,
            db=0,
            repo_root=tmp_path,
        )


@pytest.mark.skipif(os.name != "nt", reason="test-resources.ps1 面向 Windows PowerShell")
def test_test_resources_ps1_ownership_guards_and_lifecycle_with_doubles(tmp_path):
    """用无害本地进程与编译替身验证 test-resources.ps1 的异根、端口复用、旧 PID、持锁与失败回滚。"""
    fake_repo = _create_fake_repo(tmp_path)
    script = fake_repo / "dushan-test/tools/test-resources/test-resources.ps1"
    bin_dir = tmp_path / "fake-bins"
    compile_dir = tmp_path / "compile"
    compile_dir.mkdir()
    _build_fake_resource_binaries(bin_dir, compile_dir)

    base_env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))
    base_env.pop("STUB_REDIS_CRASH", None)

    # 1. 异根与空根拒绝：零创建目录、零启动。
    outside_root = tmp_path / "outside-root"
    for bad_root in (str(outside_root), str(fake_repo / "Temp"), ""):
        res = _run_ps1(
            script, ["-Action", "status", "-ResourceRoot", bad_root], base_env, fake_repo
        )
        assert res.returncode != 0
    assert not outside_root.exists()

    def start_doubles(root, mysql_port, redis_port, env):
        return _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-ResourceRoot",
                str(root),
                "-MysqlBin",
                str(bin_dir),
                "-RedisServer",
                str(bin_dir),
                "-MysqlPort",
                str(mysql_port),
                "-RedisPort",
                str(redis_port),
                "-StartupTimeoutSeconds",
                "30",
            ],
            env,
            fake_repo,
        )

    def stop_remaining(root):
        # 即使启动结果或后续断言不符合预期，也要由脚本复核进程归属后回收。
        if any((root / "pids" / name).is_file() for name in ("mysql.pid", "redis.pid")):
            stopped = _run_ps1(
                script, ["-Action", "stop", "-ResourceRoot", str(root)], base_env, fake_repo
            )
            assert stopped.returncode == 0, stopped.stdout + stopped.stderr

    # 2. 启动失败回滚：Redis 立即退出时，自动回收本次启动的假 MySQL，且不发布 resources.json。
    fail_root = fake_repo / "Temp/rollback-case"
    m_port_fail = _find_free_loopback_port()
    r_port_fail = _find_free_loopback_port({m_port_fail})
    crash_env = dict(base_env, STUB_REDIS_CRASH="1")
    try:
        fail_start = start_doubles(fail_root, m_port_fail, r_port_fail, crash_env)
        assert fail_start.returncode != 0
        assert not (fail_root / "resources.json").exists()
        assert not (fail_root / "pids/mysql.pid").exists()
        assert not (fail_root / "pids/redis.pid").exists()
        assert _is_port_free(m_port_fail)
    finally:
        stop_remaining(fail_root)

    # 3. 由当前进程独占端口，避免就绪探测与监听进程竞争绑定。
    port_reuse_root = fake_repo / "Temp/port-reuse-case"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 0))
        busy_port = listener.getsockname()[1]
        assert busy_port not in FORBIDDEN_PORTS
        listener.listen(1)
        other_port = _find_free_loopback_port({busy_port})
        try:
            port_reuse = start_doubles(port_reuse_root, busy_port, other_port, base_env)
            assert port_reuse.returncode != 0
            assert "mysql start PORT_IN_USE" in port_reuse.stderr
            assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            assert not (port_reuse_root / "resources.json").exists()
            assert not (port_reuse_root / "pids").exists()
        finally:
            stop_remaining(port_reuse_root)

    # 4. 独立进程只用于旧 PID 负例。寿命覆盖就绪等待和两次 stop 的时限。
    ready = tmp_path / "pid-ready"
    dummy = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-c",
            "import sys, time\n"
            "from pathlib import Path\n"
            "Path(sys.argv[1]).touch()\n"
            "time.sleep(150)\n",
            str(ready),
        ],
        cwd=tmp_path,
        env=base_env,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.is_file():
            assert dummy.poll() is None, "旧 PID 替身在就绪前退出"
            assert time.monotonic() < deadline, "旧 PID 替身未按时就绪"
            time.sleep(0.05)
        assert dummy.poll() is None
        stale_root = fake_repo / "Temp/old-pid-case"
        (stale_root / "pids").mkdir(parents=True)
        (stale_root / "tmp").mkdir(parents=True)
        legacy_pid_file = stale_root / "pids/redis.pid"
        legacy_record = f"{dummy.pid}\n".encode()
        legacy_pid_file.write_bytes(legacy_record)
        legacy_stop = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(stale_root)], base_env, fake_repo
        )
        assert legacy_stop.returncode != 0
        assert "redis stop OWNERSHIP_FAILED" in legacy_stop.stderr
        assert dummy.poll() is None
        assert legacy_pid_file.read_bytes() == legacy_record

        # 结构化但进程创建时间/可执行路径不符（模拟 PID 复用）：stop 同样零停且保留记录。
        reused_record = {
            "schema_version": 2,
            "service": "redis",
            "pid": dummy.pid,
            "run_id": "1" * 32,
            "resource_root": str(stale_root),
            "port": other_port,
            "executable_path": str(bin_dir / "redis-server.exe"),
            "start_time_filetime_utc": 1,
            "start_time_utc": "2020-01-01T00:00:00Z",
            "command_line": f'"{bin_dir / "redis-server.exe"}" redis-11111111111111111111111111111111.conf',
            "required_args": ["redis-11111111111111111111111111111111.conf"],
            "created_by_run": True,
        }
        reused_bytes = json.dumps(reused_record).encode()
        staged_pid = stale_root / "reused.pid"
        staged_pid.write_bytes(reused_bytes)
        staged_pid.replace(legacy_pid_file)
        reused_stop = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(stale_root)], base_env, fake_repo
        )
        assert reused_stop.returncode != 0
        assert "redis stop OWNERSHIP_FAILED" in reused_stop.stderr
        assert dummy.poll() is None
        assert legacy_pid_file.read_bytes() == reused_bytes
    finally:
        if dummy.poll() is None:
            dummy.terminate()
        dummy.wait(timeout=10)

    # 5. 正例完整生命周期（模拟 Cygwin /cygdrive/ 与独立 process_id）+ 持锁/联接点/UUID不符拒停。
    live_root = fake_repo / "Temp/live-double"
    m_port = _find_free_loopback_port()
    r_port = _find_free_loopback_port({m_port})
    manifest_path = live_root / "resources.json"
    saved_manifest = live_root / "saved.json"
    moved_tmp = live_root / "moved-tmp"
    cyg_env = dict(base_env, STUB_REDIS_CYGDRIVE="1", STUB_REDIS_SERVER_PID="2257")
    try:
        start_res = start_doubles(live_root, m_port, r_port, cyg_env)
        assert start_res.returncode == 0, start_res.stdout + start_res.stderr
        assert manifest_path.is_file()
        loaded = load_system_resources(str(manifest_path), repo_root=fake_repo)
        assert loaded["tool"] == "single"
        assert loaded["mysql_port"] == m_port
        assert loaded["redis_port"] == r_port
        assert loaded["redis_dir"].startswith("/cygdrive/")
        assert loaded["redis_server_pid"] == 2257
        assert loaded["redis_pid"] != 2257
        assert loaded["allowed_redis_dbs"] == [0, 13]

        status_ok = _run_ps1(
            script, ["-Action", "status", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert status_ok.returncode == 0, status_ok.stdout + status_ok.stderr
        assert f"port={m_port}" in status_ok.stdout
        assert f"port={r_port}" in status_ok.stdout

        # 持独占使用锁时 stop 必须拒绝且服务保持运行。
        usage_lock = ExclusiveResourceLock(
            live_root / "locks/redis-db-0.lock",
            resource_root=live_root,
            run_id=loaded["run_id"],
            purpose="active_test_holder",
        ).acquire()
        try:
            locked_stop = _run_ps1(
                script, ["-Action", "stop", "-ResourceRoot", str(live_root)], base_env, fake_repo
            )
            assert locked_stop.returncode != 0
            assert "USAGE_LOCKED" in (locked_stop.stderr + locked_stop.stdout)
        finally:
            usage_lock.release()

        # 移走 resources.json 后 status 必须报错退出非零，不回填默认端口。
        manifest_path.replace(saved_manifest)
        status_missing = _run_ps1(
            script, ["-Action", "status", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert status_missing.returncode != 0

        # 运行标记不匹配时，不能先停其中一个进程或删除其配置。
        tampered = json.loads(saved_manifest.read_bytes())
        tampered["run_id"] = uuid4().hex
        manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
        refused = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert refused.returncode != 0
        assert not _is_port_free(m_port) and not _is_port_free(r_port)
        saved_manifest.replace(manifest_path)
        extra_config = live_root / "redis/redis-unrelated.conf"
        extra_config.write_bytes(b"unrelated")

        # 移走受控 tmp 目录时 stop 必须拒绝（不继承系统 TEMP）。
        (live_root / "tmp").rename(moved_tmp)
        stop_no_tmp = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert stop_no_tmp.returncode != 0
        assert "INVALID_TEMP_DIRECTORY" in (stop_no_tmp.stderr + stop_no_tmp.stdout)
        moved_tmp.rename(live_root / "tmp")

        # 实时 MySQL server_uuid 与清单不符时，stop 必须直接报错中止且不得强杀 MySQL。
        shutdown_log = live_root / "mysql/data/shutdown.log"
        shutdown_log.touch()
        identity_query = "SELECT @@datadir, @@port, @@server_uuid, @@pid_file;"
        manifest_path.replace(saved_manifest)
        tampered_manifest = json.loads(saved_manifest.read_bytes())
        tampered_manifest["mysql_server_uuid"] = str(uuid4())
        assert tampered_manifest["mysql_server_uuid"] != loaded["mysql_server_uuid"]
        manifest_path.write_text(json.dumps(tampered_manifest), encoding="utf-8")
        stop_mismatch = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert stop_mismatch.returncode != 0
        assert "UUID_MISMATCH" in (stop_mismatch.stderr + stop_mismatch.stdout)
        assert shutdown_log.read_text(encoding="utf-8").splitlines() == [identity_query]
        assert not _is_port_free(m_port)
        assert (live_root / "pids/mysql.pid").is_file()
        assert manifest_path.is_file()
        saved_manifest.replace(manifest_path)

        # 正常停服：两个替身进程停止、PID 文件与 resources.json 清除。
        stop_ok = _run_ps1(
            script, ["-Action", "stop", "-ResourceRoot", str(live_root)], base_env, fake_repo
        )
        assert stop_ok.returncode == 0, stop_ok.stdout + stop_ok.stderr
        assert shutdown_log.read_text(encoding="utf-8").splitlines() == [
            identity_query,
            identity_query,
            "SHUTDOWN;",
        ]
        assert not manifest_path.exists()
        assert not (live_root / "redis" / loaded["redis_config"]).exists()
        assert extra_config.read_bytes() == b"unrelated"
        assert not (live_root / "pids/mysql.pid").exists()
        assert not (live_root / "pids/redis.pid").exists()
        assert _is_port_free(m_port) and _is_port_free(r_port)
    finally:
        # 先撤销本测试刻意制造的故障，再让 stop 验证原清单和进程。
        if saved_manifest.is_file():
            saved_manifest.replace(manifest_path)
        if moved_tmp.is_dir():
            moved_tmp.rename(live_root / "tmp")
        stop_remaining(live_root)


@pytest.mark.skipif(os.name != "nt", reason="multidb-resources.ps1 面向 Windows PowerShell")
def test_multidb_resources_ps1_container_ownership_and_rm_checks(tmp_path):
    """用假 wsl.exe 验证 multidb-resources.ps1 的异根、同名外属容器零停、rm 失败与非运行态即停。"""
    fake_repo = _create_fake_repo(tmp_path)
    script = fake_repo / "dushan-test/tools/test-resources/multidb-resources.ps1"
    wsl_bin = tmp_path / "fake-wsl-bin"
    compile_dir = tmp_path / "compile-wsl"
    state_dir = tmp_path / "docker-state"
    compile_dir.mkdir()
    state_dir.mkdir()
    _build_fake_wsl_exe(wsl_bin, compile_dir)

    env = dict(
        os.environ,
        PATH=str(wsl_bin) + os.pathsep + os.environ["PATH"],
        STUB_DOCKER_STATE_DIR=str(state_dir),
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        TMPDIR=str(tmp_path),
    )

    # 1. 异根拒绝：零 wsl 调用。
    bad = _run_ps1(
        script,
        ["-Action", "status", "-Databases", "postgresql", "-ResourceRoot", str(tmp_path / "ext")],
        env,
        fake_repo,
    )
    assert bad.returncode != 0
    assert not (state_dir / "invocations.log").exists()

    # 2. 同名外属容器：start/stop/status 全部拒绝，且 rm.log 为空（零删除）。
    task_root = fake_repo / "Temp/multidb-case"
    task_root.mkdir(parents=True)
    import hashlib

    scope_id = hashlib.sha256(str(task_root).lower().encode("utf-8")).hexdigest()[:12]
    scoped_name = f"dushan-multidb-{scope_id}-postgresql"
    foreign_cid = "foreigncontainerid0000000000000000000000000000000000000000000001"
    (state_dir / f"{foreign_cid}.container").write_text(
        f"{foreign_cid}|/{scoped_name}|running|true|otherscope|C:\\other|other_run|postgresql",
        encoding="utf-8",
    )
    for action in ("status", "start", "stop"):
        res = _run_ps1(
            script,
            ["-Action", action, "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert res.returncode != 0, f"{action} 面对外属同名容器必须拒绝"
    assert not (state_dir / "rm.log").exists()
    (state_dir / f"{foreign_cid}.container").unlink()

    # 3. 容错检查（Wait-Ready 遇到 exited 容器立即失败并回滚）：
    exited_env = dict(env, STUB_CONTAINER_START_STATUS="exited")
    exited_res = _run_ps1(
        script,
        ["-Action", "start", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
        exited_env,
        fake_repo,
    )
    assert exited_res.returncode != 0
    assert "NOT_RUNNING" in (exited_res.stderr + exited_res.stdout)
    assert not (task_root / "resources.json").exists()
    assert list(state_dir.glob("*.container")) == []

    # 4. 登记的本任务容器：docker rm 返回非零或残留同 ID 时 stop 必须报错；正常时清理干净。
    owned_cid = "2" * 64
    (state_dir / f"{owned_cid}.container").write_text(
        f"{owned_cid}|/{scoped_name}|running|true|{scope_id}|{task_root}|22222222222222222222222222222222|postgresql",
        encoding="utf-8",
    )
    (task_root / "containers.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "resource_root": str(task_root),
                "scope_id": scope_id,
                "tool": "multidb",
                "containers": {
                    "postgresql": {
                        "name": scoped_name,
                        "container_id": owned_cid,
                        "initialized": True,
                        "instance_id": "123456",
                        "run_id": "22222222222222222222222222222222",
                        "resource_root": str(task_root),
                        "scope_id": scope_id,
                        "database": "postgresql",
                        "port": 35432,
                        "url": "postgresql+asyncpg://postgres:p@127.0.0.1:35432/native",
                        "created_at_utc": "2026-12-13T00:00:00Z",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    rm_fail = _run_ps1(
        script,
        ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
        dict(env, STUB_RM_FAIL="1"),
        fake_repo,
    )
    assert rm_fail.returncode != 0
    assert "REMOVE_FAILED" in (rm_fail.stderr + rm_fail.stdout)

    rm_stale = _run_ps1(
        script,
        ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
        dict(env, STUB_RM_LEAVE_STALE="1"),
        fake_repo,
    )
    assert rm_stale.returncode != 0
    assert "STILL_PRESENT" in (rm_stale.stderr + rm_stale.stdout)

    # 持锁时 stop 拒绝
    tracked = json.loads((task_root / "containers.json").read_bytes())["containers"]["postgresql"]
    published = {**tracked, "tool": "multidb", "schema_version": 2, "name": "postgresql"}
    (task_root / "resources.json").write_text(json.dumps([published]), encoding="utf-8")
    (task_root / "locks").mkdir(exist_ok=True)
    lock = ExclusiveResourceLock(
        task_root / "locks/multidb-postgresql.lock",
        resource_root=task_root,
        run_id="22222222222222222222222222222222",
        purpose="multidb_hold",
    ).acquire()
    try:
        rm_locked = _run_ps1(
            script,
            ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert rm_locked.returncode != 0
        assert "USAGE_LOCKED" in (rm_locked.stderr + rm_locked.stdout)
    finally:
        lock.release()

    # 锁目录出现联接点时 stop 必须拒绝。
    junction_target = tmp_path / "junction-target"
    junction_target.mkdir()
    junction_lock = task_root / "locks/bad.lock"
    mklink_res = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction_lock), str(junction_target)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert mklink_res.returncode == 0, mklink_res.stdout + mklink_res.stderr
    try:
        rm_junction = _run_ps1(
            script,
            ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert rm_junction.returncode != 0
        assert "REPARSE_ENTRY" in (rm_junction.stderr + rm_junction.stdout)
    finally:
        subprocess.run(["cmd", "/c", "rmdir", str(junction_lock)], capture_output=True, timeout=15)

    rm_ok = _run_ps1(
        script,
        ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
        env,
        fake_repo,
    )
    assert rm_ok.returncode == 0, rm_ok.stdout + rm_ok.stderr
    assert list(state_dir.glob("*.container")) == []
    assert not (task_root / "resources.json").exists()

    # 5. opengauss 与 kingbase 经由 ProcessStartInfo 传递单层双引号，禁止出现双重转义 \"。
    assert _is_port_free(35433) and _is_port_free(35434)
    import threading

    argv_log = state_dir / "argv.log"
    if argv_log.exists():
        argv_log.unlink()
    stop_watcher = threading.Event()
    opened_sockets: dict[int, socket.socket] = {}

    def watch_and_bind_ports():
        db_ports = {"opengauss": 35433, "kingbase": 35434}
        while not stop_watcher.is_set():
            for container_file in state_dir.glob("*.container"):
                text = container_file.read_text(encoding="utf-8")
                for db_name, port in db_ports.items():
                    if f"|{db_name}" in text and port not in opened_sockets:
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.bind(("127.0.0.1", port))
                        sock.listen(5)
                        opened_sockets[port] = sock
            time.sleep(0.02)

    watcher = threading.Thread(target=watch_and_bind_ports, daemon=True)
    watcher.start()
    try:
        for db_name in ("opengauss", "kingbase"):
            quote_start = _run_ps1(
                script,
                [
                    "-Action",
                    "start",
                    "-Databases",
                    db_name,
                    "-ResourceRoot",
                    str(task_root),
                ],
                env,
                fake_repo,
            )
            assert quote_start.returncode == 0, quote_start.stdout + quote_start.stderr
    finally:
        stop_watcher.set()
        watcher.join(timeout=5)
        for sock in opened_sockets.values():
            sock.close()
        for db_name in ("opengauss", "kingbase"):
            _run_ps1(
                script,
                [
                    "-Action",
                    "stop",
                    "-Databases",
                    db_name,
                    "-ResourceRoot",
                    str(task_root),
                ],
                env,
                fake_repo,
            )

    raw_args = argv_log.read_text(encoding="utf-8").splitlines()
    assert 'gsql -d postgres -p 5432 -c "SELECT 1"' in raw_args
    assert (
        "gsql -d postgres -p 5432 -c \"CREATE DATABASE native OWNER gaussdb DBCOMPATIBILITY 'PG'\""
        in raw_args
    )
    assert (
        "LD_LIBRARY_PATH=/kb/kingbase/lib /kb/kingbase/bin/ksql -U kingbase -d test -p 54321 "
        '-c "CREATE DATABASE native"' in raw_args
    )
    assert not any('\\"' in arg for arg in raw_args)


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("phase", ["after_scan", "after_stop", "replaced", "already_in_use"])
def test_usage_registration_is_serialized_with_stop(tmp_path, phase):
    repo = _create_fake_repo(tmp_path)
    root = repo / "Temp/instance"
    manifest = _make_manifest(root, 33111, 33112, [0])
    record = json.loads(manifest.read_bytes())
    lock = ExclusiveResourceLock(
        root / "locks/mysql-instance.lock",
        resource_root=root,
        run_id=record["run_id"],
        purpose="database",
    )
    scanned = root / "scanned"
    resume = root / "resume"
    stop = root / "probe.ps1"
    stop.write_text(
        r"""
$ErrorActionPreference = 'Stop'
. "$env:COMMON"
$lifecycle = Enter-LifecycleLock "$PSScriptRoot/lifecycle.lock"
try {
    Assert-NoActiveUsageLocks "$PSScriptRoot/locks" 'stop' 'single'
    [IO.File]::WriteAllText("$PSScriptRoot/scanned", 'ok')
    $limit = [DateTime]::UtcNow.AddSeconds(12)
    while (-not [IO.File]::Exists("$PSScriptRoot/resume")) {
        if ([DateTime]::UtcNow -gt $limit) { throw 'barrier timeout' }
        Start-Sleep -Milliseconds 25
    }
    [IO.File]::Delete("$PSScriptRoot/resources.json")
} finally {
    $lifecycle.Dispose()
}
""",
        encoding="ascii",
    )
    env = dict(os.environ, COMMON=str(RESOURCE_COMMON_PS1))
    if phase == "already_in_use":
        lock.acquire()
        try:
            result = _run_ps1(stop, [], env, repo, timeout=20)
            assert result.returncode != 0 and "USAGE_LOCKED" in result.stderr
            assert manifest.is_file() and not scanned.exists()
        finally:
            lock.release()
        return

    with subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(stop),
        ],
        cwd=repo,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            deadline = time.monotonic() + 10
            while not scanned.exists():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.025)
            if phase == "after_scan":
                with pytest.raises(ResourceOwnershipError, match="独占锁"):
                    lock.acquire()
        finally:
            resume.touch()
            try:
                _, stderr = process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
            finally:
                lock.release()
        assert process.returncode == 0, stderr
    if phase == "after_scan":
        assert not lock.lock_path.exists()
        return
    if phase == "replaced":
        record["run_id"] = uuid4().hex
        manifest.write_text(json.dumps(record), encoding="utf-8")
    try:
        with pytest.raises(ResourceOwnershipError, match="运行"):
            lock.acquire()
    finally:
        lock.release()


def test_multidb_usage_rechecks_the_requested_database_run(tmp_path):
    root = tmp_path / "Temp/multi"
    root.mkdir(parents=True)
    run_id = uuid4().hex
    targets = [
        {"name": name, "resource_root": str(root), "run_id": run}
        for name, run in (("tidb", run_id), ("postgresql", uuid4().hex))
    ]
    (root / "resources.json").write_text(json.dumps(targets), encoding="utf-8")
    lock = ExclusiveResourceLock(
        root / "locks/member-auth-postgresql.lock",
        resource_root=root,
        run_id=run_id,
        purpose="auth",
    )
    try:
        with pytest.raises(ResourceOwnershipError, match="运行"):
            lock.acquire()
    finally:
        lock.release()
    assert not lock.lock_path.exists()


def _stub_script(repo, filename, stub):
    script = repo / "dushan-test/tools/test-resources" / filename
    text = script.read_text(encoding="utf-8-sig")
    dispatch = "\nswitch ($Action) {"
    assert text.count(dispatch) == 1
    script.write_text(text.replace(dispatch, "\n" + stub + dispatch), encoding="utf-8-sig")
    return script


_SINGLE_STUB = r"""
function Resolve-MysqlBinaries { return @{ BaseDir = $baseDir; Mysqld = 'stub' } }
function Resolve-RedisBinaries { return @{ RedisServer = 'stub' } }
function Test-PortInUse { return $false }
function Start-ManagedProcess {
    [IO.File]::AppendAllText($env:CALLS, "launch ")
    throw 'private-failure-marker'
}
function Stop-Process { throw 'unexpected process operation' }
"""


_MULTI_STUB = r"""
$script:instances = @{}
function Test-Port { return $script:instances.Count -gt 0 }
function Resolve-MysqlClientForTidb { return 'fake-mysql' }
function Invoke-ExternalCommand([string]$FileName, [string[]]$Arguments, [string]$InputText) {
    if ($FileName -eq 'fake-mysql') {
        if ($InputText -match 'ALTER USER|CREATE DATABASE|dushan_test_run') {
            [IO.File]::AppendAllText($env:CALLS, 'write ')
        }
        if ($Arguments -contains '-e') {
            [IO.File]::AppendAllText($env:CALLS, 'probe ')
            return @{ ExitCode=0; StdOut='foreign|test-uuid' }
        }
        return @{ ExitCode=0; StdOut='DUSHAN:test-uuid' }
    }
    return @{ ExitCode = 0 }
}
function Invoke-Docker([string[]]$DockerArgs, [string]$InputText) {
    $op = $DockerArgs[0]
    [IO.File]::AppendAllText($env:CALLS, "$op ")
    switch ($op) {
        'inspect' {
            $instance = $script:instances[$DockerArgs[-1]]
            if ($null -eq $instance) {
                return @{ ExitCode=1; StdErr='No such object' }
            }
            if ($DockerArgs -contains '{{.Config.Hostname}}') {
                return @{ ExitCode=0; StdOut="tidb-$runId" }
            }
            return @{ ExitCode=0; StdOut=$instance }
        }
        'run' {
            $id = 'a' * 64
            $labelRun = $runId
            if ($env:MODE -eq 'foreign') { $labelRun = 'b' * 32 }
            $line = "$id|/$containerName|running|true|$scopeId|$run|$labelRun|$name"
            $script:instances[$id] = $line
            $script:instances[$containerName] = $line
            if ($env:MODE -eq 'unconfirmed') { $script:instances.Clear(); return @{ ExitCode=0 } }
            if ($env:MODE -eq 'timeout') { throw [TimeoutException]::new('private-failure-marker') }
            if ($env:MODE -in @('missing','foreign')) { $id = '' }
            foreach ($arg in $DockerArgs) {
                if ($arg -match '^(?:POSTGRES|GS|DB|DM|OB_TENANT|OB_SYS)_PASSWORD=(.+)$') {
                    $digest = [Security.Cryptography.SHA256]::Create().ComputeHash($utf8NoBom.GetBytes($Matches[1]))
                    [IO.File]::AppendAllText($env:CALLS, ([BitConverter]::ToString($digest).Replace('-', '') + ' '))
                }
            }
            return @{ ExitCode=0; StdOut=$id }
        }
        'exec' {
            if ($InputText) {
                $source = switch ($name) {
                    'dm' { 'V$RLOG' }
                    'oceanbase' { '@@server_uuid' }
                    default { 'pg_control_system()' }
                }
                if (-not $InputText.Contains($source)) { throw 'wrong identity query' }
                if ($env:MODE -eq 'no-identity') { return @{ ExitCode=0; StdOut='' } }
                if (-not $InputText.Contains('dushan_test_run')) {
                    return @{ ExitCode=0; StdOut='DUSHAN:123456' }
                }
                foreach ($part in @('CREATE TABLE dushan_test_run', 'INSERT INTO dushan_test_run',
                                    $runId, $containerId, $scopeId, 'COUNT(*)')) {
                    if (-not $InputText.Contains($part)) { throw 'incomplete marker' }
                }
                if ($env:MODE -eq 'marker-failure') { return @{ ExitCode=19; StdErr='private-failure-marker' } }
                [IO.File]::AppendAllText($env:CALLS, 'write ')
                $row = "DUSHAN:$runId|123456|$containerId|$scopeId|123456"
                if ($env:MODE -eq 'duplicate') { $row += "`n$row" }
                if ($env:MODE -eq 'wrong-marker') { $row = $row.Replace($runId, 'other') }
                return @{ ExitCode=0; StdOut=$row }
            }
            if (($DockerArgs -join ' ') -match '(?i)select\s+1') {
                [IO.File]::AppendAllText($env:CALLS, 'query ')
                if ($env:MODE -eq 'query-failure') {
                    return @{ ExitCode=17; StdErr='private-failure-marker' }
                }
            }
            return @{ ExitCode=0; StdOut='ok'; StdErr='' }
        }
        'rm' {
            if ($name -eq 'tidb') { [IO.File]::AppendAllText($env:CALLS, $DockerArgs[-1] + ' ') }
            if ($env:MODE -eq 'query-failure') { throw 'private-rollback-marker' }
            $script:instances.Clear()
            return @{ ExitCode=0 }
        }
        default { throw 'unexpected docker operation' }
    }
}
if ($env:MODE -eq 'save') { function Save-TrackingMap { throw 'private-failure-marker' } }
if ($env:MODE -eq 'no-query') { $specs.dm.Remove('VerifyReady') }
"""


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("entry", ["test-resources.ps1", "multidb-resources.ps1"])
@pytest.mark.parametrize("action", ["start", "stop"])
def test_resource_entry_rejects_other_manifest_before_writing(tmp_path, entry, action):
    repo = _create_fake_repo(tmp_path)
    root = repo / "Temp/shared"
    root.mkdir()
    single = entry == "test-resources.ps1"
    script = _stub_script(repo, entry, _SINGLE_STUB if single else _MULTI_STUB)
    row = {"resource_root": str(root), "run_id": uuid4().hex, "schema_version": 2}
    foreign = [dict(row, tool="multidb", name="dm")] if single else dict(row, tool="single")
    (root / "resources.json").write_text(json.dumps(foreign), encoding="utf-8")
    (root / "lifecycle.lock").write_bytes(b"original lock data")
    (root / "extra").write_bytes(b"unrelated")
    before = {file.name: file.read_bytes() for file in root.iterdir()}
    args = ["-Action", action, "-ResourceRoot", str(root)]
    if not single:
        args += ["-Databases", "dm"]
    calls = tmp_path / "calls"
    result = _run_ps1(script, args, dict(os.environ, CALLS=str(calls)), repo)
    assert {file.name: file.read_bytes() for file in root.iterdir() if file.is_file()} == before
    assert result.returncode != 0 and not calls.exists()
    assert set(root.iterdir()) == {root / name for name in before}


@pytest.mark.skipif(os.name != "nt", reason="Windows junction")
@pytest.mark.parametrize("marked", [True, False])
def test_mysql_junction_rejected_before_init_or_start(tmp_path, marked):
    repo = _create_fake_repo(tmp_path)
    script = _stub_script(repo, "test-resources.ps1", _SINGLE_STUB)
    root = repo / "Temp/shared"
    link = root / "mysql/data"
    link.parent.mkdir(parents=True)
    target = tmp_path / "outside"
    target.mkdir()
    if marked:
        (target / "mysql.ibd").touch()
        (target / ".dushan-owner.json").write_text(
            json.dumps(
                {
                    "tool": "single",
                    "schema_version": 2,
                    "resource_root": str(root),
                    "run_id": uuid4().hex,
                }
            ),
            encoding="utf-8",
        )
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, timeout=10)
    calls = tmp_path / "calls"
    try:
        result = _run_ps1(
            script,
            ["-Action", "start", "-ResourceRoot", str(root)],
            dict(os.environ, CALLS=str(calls)),
            repo,
        )
        assert result.returncode != 0
        assert not calls.exists()
        assert "REPARSE" in result.stderr
    finally:
        link.rmdir()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_mysql_rejects_unowned_existing_data(tmp_path):
    repo = _create_fake_repo(tmp_path)
    script = _stub_script(repo, "test-resources.ps1", _SINGLE_STUB)
    root = repo / "Temp/shared"
    data = root / "mysql/data"
    data.mkdir(parents=True)
    (data / "mysql.ibd").touch()
    calls = tmp_path / "calls"
    result = _run_ps1(
        script,
        ["-Action", "start", "-ResourceRoot", str(root)],
        dict(os.environ, CALLS=str(calls)),
        repo,
    )
    assert result.returncode != 0 and not calls.exists()


def _run_container_stub(tmp_path, mode, db="dm"):
    repo = _create_fake_repo(tmp_path)
    script = _stub_script(repo, "multidb-resources.ps1", _MULTI_STUB)
    root = repo / "Temp/instance"
    log = tmp_path / "calls"
    result = _run_ps1(
        script,
        ["-Action", "start", "-Databases", db, "-ResourceRoot", str(root)],
        dict(os.environ, CALLS=str(log), MODE=mode),
        repo,
    )
    return result, root, log.read_text(encoding="utf-8").split()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_tidb_foreign_endpoint_cannot_receive_bootstrap_or_marker(tmp_path):
    result, root, calls = _run_container_stub(tmp_path, "wrong-endpoint", "tidb")
    assert "probe" in calls and "write" not in calls
    assert result.returncode != 0 and "INVALID_INSTANCE" in result.stderr
    assert calls.count("rm") == 1 and calls[calls.index("rm") + 1] == "a" * 64
    assert not (root / "resources.json").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("mode", ["save", "timeout", "missing", "foreign"])
def test_container_creation_reconciles_before_rollback(tmp_path, mode):
    result, root, calls = _run_container_stub(tmp_path, mode)
    assert result.returncode != 0 and "run" in calls
    after = calls[calls.index("run") + 1 :]
    assert "inspect" in after
    assert after.count("rm") == (0 if mode == "foreign" else 1)
    assert not (root / "resources.json").exists()
    assert "private-failure-marker" not in result.stdout + result.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_missing_container_response_without_matching_name_never_removes(tmp_path):
    result, root, calls = _run_container_stub(tmp_path, "unconfirmed")
    assert result.returncode != 0 and "UNCONFIRMED" in result.stderr
    assert calls[-2:] == ["run", "inspect"]
    assert not (root / "containers.json").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("mode", ["no-identity", "duplicate", "wrong-marker", "marker-failure"])
def test_container_rejects_unverified_run_before_publish(tmp_path, mode):
    result, root, calls = _run_container_stub(tmp_path, mode)
    assert result.returncode != 0
    assert not (root / "resources.json").exists()
    assert "rm" in calls
    assert "private-failure-marker" not in result.stdout + result.stderr
    if mode == "no-identity":
        assert "write" not in calls
    if mode == "marker-failure":
        assert "QUERY_FAILED exit=19" in result.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("mode", ["query-failure", "no-query"])
def test_dm_requires_successful_target_query_before_publish(tmp_path, mode):
    result, root, calls = _run_container_stub(tmp_path, mode)
    assert result.returncode != 0
    assert not (root / "resources.json").exists()
    if mode == "query-failure":
        assert "query" in calls
        assert "exit=17" in result.stderr
        tracking = json.loads((root / "containers.json").read_text(encoding="utf-8"))
        assert tracking["containers"]["dm"]["initialized"] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_tool_and_rollback_diagnostics_exclude_external_text(tmp_path):
    result, root, calls = _run_container_stub(tmp_path, "query-failure", "postgresql")
    assert result.returncode != 0 and "rm" in calls
    output = result.stdout + result.stderr
    assert "private-failure-marker" not in output
    assert "private-rollback-marker" not in output
    assert "ROLLBACK" in output and "exit=17" in output
    for path in root.rglob("*"):
        if path.is_file():
            assert b"private-" not in path.read_bytes()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_single_resource_launch_error_excludes_external_text(tmp_path):
    repo = _create_fake_repo(tmp_path)
    script = _stub_script(repo, "test-resources.ps1", _SINGLE_STUB)
    calls = tmp_path / "calls"
    result = _run_ps1(
        script,
        ["-Action", "start"],
        dict(os.environ, CALLS=str(calls)),
        repo,
    )
    assert result.returncode != 0 and calls.exists()
    assert "private-failure-marker" not in result.stdout + result.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("db", ["postgresql", "opengauss", "kingbase", "dm", "oceanbase"])
def test_consumer_password_matches_new_service_on_each_run(tmp_path, db, monkeypatch):
    from hashlib import sha256

    from sqlalchemy.engine import make_url

    from fixtures.database_fixtures import load_database_targets
    from fixtures.resource_ownership import load_multidb_targets

    digests = set()
    for i in range(2):
        result, root, calls = _run_container_stub(tmp_path / str(i), "ready", db)
        assert result.returncode == 0, result.stderr
        path = root / "resources.json"
        (row,) = load_multidb_targets(str(path), repo_root=root.parents[1])
        monkeypatch.setattr("fixtures.resource_ownership.REPO_ROOT", root.parents[1])
        fixture = load_database_targets(path.read_text(encoding="utf-8"))[-1]
        assert fixture["url"] == row["url"]
        assert fixture["instance_id"] == row["instance_id"] == "123456"
        assert calls.count("write") == (1 if db == "dm" else 2)
        tracking = json.loads((root / "containers.json").read_bytes())
        assert tracking["containers"][db]["instance_id"] == row["instance_id"]
        tracking["containers"][db]["instance_id"] = "foreign"
        (root / "containers.json").write_text(json.dumps(tracking), encoding="utf-8")
        with pytest.raises(ResourceOwnershipError, match="容器跟踪记录"):
            load_multidb_targets(str(path), repo_root=root.parents[1])
        password = make_url(row["url"]).password
        assert password is not None
        digest = sha256(password.encode()).hexdigest().upper()
        assert calls.count(digest) == (2 if db == "oceanbase" else 1)
        assert password not in result.stdout + result.stderr
        digests.add(digest)
    assert len(digests) == 2
    assert not re.search(
        r"""(?im)^\s*\$\w*password\s*=\s*['"]""",
        MULTIDB_RESOURCES_PS1.read_text(encoding="utf-8-sig"),
    )


@pytest.mark.parametrize("ids", [None, [], [1]])
def test_drift_query_requires_column_definitions(ids):
    from unittest.mock import MagicMock

    import dev_db_drift

    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.description = None
    with pytest.raises(ValueError, match="列定义"):
        dev_db_drift.rows_by_id(connection, "example", "items", only_ids=ids)
    cursor.fetchall.assert_not_called()


def test_drift_interrupted_report_write_preserves_previous_report(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    import dev_db_drift as drift

    report_dir = tmp_path / "Temp/reports"
    report_dir.mkdir(parents=True)
    output = report_dir / "dev-db-drift.json"
    output.write_bytes(b'{"previous": true}')
    data = tmp_path / "local.json"
    data.write_text(json.dumps({"mysql_port": 1234, "root_password": ""}), encoding="utf-8")
    monkeypatch.setattr(drift, "REPO", tmp_path)
    monkeypatch.setattr(drift, "resolve_release_sql_files", lambda _: [])
    monkeypatch.setattr(drift, "connect", Mock())
    monkeypatch.setattr(drift, "verify_dev_connection", Mock())
    monkeypatch.setattr(drift, "owned_mysql_database", lambda **kw: nullcontext((None, "db", None)))
    monkeypatch.setattr(drift, "schema", lambda *args: ([],))
    monkeypatch.setattr(drift, "compare_schema", lambda *args, **kw: ([], {}))
    monkeypatch.setattr(drift, "compare_seeds", lambda *args, **kw: {})
    write = Path.write_text

    def interrupt(path, text, **kwargs):
        write(path, text[:3], **kwargs)
        raise OSError("write interrupted")

    monkeypatch.setattr(Path, "write_text", interrupt)
    with pytest.raises(OSError, match="write interrupted"):
        drift.main(
            [
                "--report-dir",
                str(report_dir),
                "--dev-resources",
                str(data),
                "--dev-state",
                str(data),
            ]
        )
    assert output.read_bytes() == b'{"previous": true}'
    assert list(report_dir.iterdir()) == [output]
