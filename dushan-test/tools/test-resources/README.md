# 本地测试库资源脚本

`test-resources.ps1` 在 Windows（PowerShell 5.1+）上管理独占的本地 MySQL 8.4 与 Redis 测试进程，不依赖 Docker，不注册 Windows 服务，所有数据、配置、日志、PID 与临时文件均存放在仓库根目录的 `Temp/test-resources/` 下。

## 使用边界

- 单库和多库分别使用仓库下的 `Temp/test-resources/` 和 `Temp/multidb/`。自定义 `-ResourceRoot` 时也要分开，限当前用户可访问的本机专用目录。清单、容器跟踪表和配置只留在本机，不提交、不上传、不附在诊断中。
- 无密码例外限单用户隔离主机上短时独占的一轮测试。单库夹具通过回环地址访问无密码 MySQL、Redis，TiDB 仅在容器首次探活及设密时使用无密码连接。禁止在共享主机、端口转发或有其他不受信任本地进程的环境使用。测试任务须持有资源使用锁，结束或中断后释放锁并立即停止本轮实例。不能满足条件时不要启动。
- 两个入口先持有同一资源根的生命周期锁，核对 `tool`、版本、规范根路径、运行标识及跟踪记录。单库为对象，多库为非空数组，每项分别声明归属。缺字段、记录冲突或遇到异类资源根时停下保留现场。旧格式须由原管理方核实和处置，不改写字段冒领。

## 准备

本脚本不在仓库中写死本机程序路径，启动前通过参数或环境变量提供：

- 用 `-MysqlBin` 或环境变量 `DUSHAN_TEST_MYSQL_BIN` 指定 MySQL 8.4 的 `bin` 目录或 `mysqld.exe`。单机启动时，`mysqld.exe`、`mysqladmin.exe` 和 `mysql.exe` 必须位于同一目录。备份测试另需同目录的 `mysqldump.exe`。多库启动 TiDB 也需要 `mysql.exe`。
- Redis：`-RedisServer` 或环境变量 `DUSHAN_TEST_REDIS_SERVER`（指向 `redis-server.exe` 或所在目录）；同目录须包含 `redis-cli.exe`
- 总超时参数：`test-resources.ps1` 支持 `-StartupTimeoutSeconds`（默认 `180`）与 `-StopTimeoutSeconds`（默认 `30`）；`multidb-resources.ps1` 支持 `-StartupTimeoutSeconds`（默认 `420`）、`-MysqlBin`、`-SystemResources` 与 `-WslDistro`（默认 `Ubuntu-24.04`，可由 `DUSHAN_WSL_DISTRO` 覆盖）

默认端口：

- MySQL：`33181`（可用 `-MysqlPort` 覆盖）
- Redis：`6381`（可用 `-RedisPort` 覆盖）

## 启动

```powershell
# 方式一：通过参数传入可执行路径
powershell -ExecutionPolicy Bypass -File .\dushan-test\tools\test-resources\test-resources.ps1 `
    -Action start `
    -MysqlBin "<MySQL-8.4-bin目录>" `
    -RedisServer "<redis-server.exe路径>"

# 方式二：通过环境变量提供路径，并按需指定端口
$env:DUSHAN_TEST_MYSQL_BIN = "<MySQL-8.4-bin目录>"
$env:DUSHAN_TEST_REDIS_SERVER = "<redis-server.exe路径>"
powershell -ExecutionPolicy Bypass -File .\dushan-test\tools\test-resources\test-resources.ps1 `
    -Action start `
    -MysqlPort 33181 `
    -RedisPort 6381
```

启动行为说明：

- 启动前验证专用资源根（默认 `Temp/test-resources`，可用 `-ResourceRoot` 指定仓库 `Temp/` 下的独立子目录，拒绝越界或符号链接）并获取生命周期独占锁；检查目标端口占用与必要工具，缺失即报错退出。
- MySQL 使用 `mysqld --no-defaults`（不读取系统 `my.ini`），仅绑定 `127.0.0.1`，关闭 `mysqlx`；仅对空的专用数据目录执行 `--initialize-insecure`，创建、初始化、启动前检查目录和标记的整条路径。复用要求同时存在 `mysql.ibd` 和本工具写入且根路径匹配的 `.dushan-owner.json`，就绪后实时核验 `mysqladmin variables` 返回的 `datadir`、`port`、`pid_file` 与 `server_uuid`。
- Redis 生成本次唯一命名的 `redis-<run_id>.conf`，以工作目录相对路径启动（兼容 Cygwin / msys2 编译的 Redis），仅绑定 `127.0.0.1`，关闭 RDB 与 AOF 持久化，就绪后核验 `PING`、`CONFIG GET dir`（支持 `/cygdrive/<盘符>/` 与 `/<盘符>/` 规范化）与 `INFO server`（`run_id`、`process_id` 记为 `redis_server_pid`、`tcp_port`）。
- 进程跟踪文件（`pids/mysql.pid`、`pids/redis.pid`）以 JSON 记录 PID、进程创建时间、可执行文件绝对路径、完整命令行、必需参数、端口、任务根与 `run_id`。
- 启动成功后原子写入 `resources.json`（包含 `tool=single`、`redis_config`、`schema_version`、`run_id`、`resource_root`、`lock_dir`、`allowed_redis_dbs` 及 MySQL/Redis 实时实例身份），失败时仅回滚本次启动的进程且不发布清单。

## 查看状态

```powershell
powershell -ExecutionPolicy Bypass -File .\dushan-test\tools\test-resources\test-resources.ps1 -Action status
```

## 运行集成测试

在仓库根目录的 PowerShell 中，按启动输出将 `DUSHAN_SYSTEM_RESOURCES` 设为本轮单机清单 `resources.json` 的路径。下例使用默认资源根。若指定了 `-ResourceRoot`，请改用实际路径。

```powershell
$env:DUSHAN_SYSTEM_RESOURCES = (Resolve-Path -LiteralPath .\Temp\test-resources\resources.json -ErrorAction Stop).Path
```

系统测试直接读取该路径。下例选取三个 `module_system` 测试文件。

```powershell
.\dushan-test\run-tests.ps1 -Python .\dushan-backend\.venv\Scripts\python.exe `
    -Paths @('module_system/test_readonly_seed.py', 'module_system/test_readonly_visible_pages.py', 'module_system/test_unattended_crud_contracts.py')
```

框架测试使用受管资源时，须通过下表中的脚本获取租约。在同一 PowerShell 会话中将本轮清单的 `database_test_urls` 作为非空 JSON 数组传给 `DUSHAN_DATABASE_TEST_URLS`。用 `-InputObject` 传入整个数组，避免管道逐项展开后把单个目标序列化为对象。

```powershell
$manifest = Get-Content -LiteralPath $env:DUSHAN_SYSTEM_RESOURCES -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
$env:DUSHAN_DATABASE_TEST_URLS = ConvertTo-Json -InputObject $manifest.database_test_urls -Depth 4 -Compress
```

每个单机目标须保留 `name`、`url`、`resource_root`、`run_id` 和 `instance_id`。仅提供名称和 URL 会被拒绝。框架夹具每次取连接时都会核对实际实例、当前库和 `dushan_test_run` 中的运行标记。不要打印清单或连接信息。

安全模块双进程测试无论是否启用缓存，都要把同一个 MySQL 目标作为**单个完整 JSON 对象**传给 `DUSHAN_SECURITY_MYSQL`。不能传数组、路径或裸 URL。保留上面的 `DUSHAN_DATABASE_TEST_URLS` 供脚本获取数据库租约。`cached=True` 另需通过 `DUSHAN_SECURITY_TEST_REDIS` 提供本轮独立 Redis 的连接对象。

```powershell
if ($manifest.database_test_urls.Count -ne 1 -or $manifest.database_test_urls[0].name -cne 'mysql') {
    throw 'Expected one MySQL target'
}
$env:DUSHAN_SECURITY_MYSQL = ConvertTo-Json -InputObject $manifest.database_test_urls[0] -Depth 4 -Compress
.\dushan-test\run-tests.ps1 -Python .\dushan-backend\.venv\Scripts\python.exe `
    -Paths @('framework/starter_security/test_multi_worker_mysql.py')
```

受管框架测试只支持 `dushan-test/` 下的三个入口。数据库目标文件存放非空 JSON 数组，Redis 目标文件存放一个 JSON 对象。文件参数优先于同类环境变量。请像保护清单一样保护这两类文件。

| 入口 | 数据库目标 | Redis 目标 |
| --- | --- | --- |
| `run-tests.ps1` | `DUSHAN_DATABASE_TEST_URLS` | `DUSHAN_CACHE_TEST_REDIS` |
| `run-database-tests.ps1` | `-TargetsFile` | `DUSHAN_CACHE_TEST_REDIS` |
| `run-cache-tests.ps1` | `-DatabaseTargets`，省略时继承 `DUSHAN_DATABASE_TEST_URLS` | `-RedisFile` |

受管缓存目标须保留顶层 `resource_root`、`run_id`，并提供 `host`、`port` 及非空 `clients` 数组（各项含 `name`、`db`）。脚本核对本轮清单中的回环地址和端口，确认库号在 `allowed_redis_dbs` 中（可为 `0`），按逻辑库持有租约至子进程退出。只有父脚本向子进程传递缓存配置时才移除上述两个租约字段。不要自行删除字段或绕过脚本。直接运行 pytest 仅适用于离线测试或独立外部实例。

说明：

- 系统集成测试会在该测试 MySQL 实例中创建独立随机库并在退出时删除；测试夹具会校验资源清单文件本身与 `mysql_datadir` 位于仓库 `Temp/` 下，并在清空 Redis 前实时核对 `CONFIG GET dir` 与清单中的 `redis_dir` 一致，防止误连开发库。
- `module_infra` 的备份集成测试会从资源清单的 `mysql_bin` 目录查找 `mysqldump`；请确保 `mysqldump.exe` 与 `mysqld.exe` 位于同一目录。
- 测试结束后用 `Remove-Item Env:DUSHAN_SYSTEM_RESOURCES` 清除本轮清单路径。若设置了框架目标，再执行 `Remove-Item Env:DUSHAN_DATABASE_TEST_URLS` 和 `Remove-Variable manifest`。若运行了双进程示例，再执行 `Remove-Item Env:DUSHAN_SECURITY_MYSQL`。

## 停止

```powershell
powershell -ExecutionPolicy Bypass -File .\dushan-test\tools\test-resources\test-resources.ps1 -Action stop
```

- 停止前先获取生命周期锁并确认 `locks/` 下无测试任务持锁，随后同时核对进程创建时间、可执行文件绝对路径与命令行参数；归属未知或发生 PID 复用时拒绝停止并保留记录。停止完成后移除 `resources.json` 防止旧清单复用。
- 停止仅移除核准的 PID 记录、清单和清单中对应本轮运行标识的 Redis 配置。数据和日志保留在专用目录。确认已停止、无持锁任务，并逐一核实目录归属与内容后再按本地留存策略清理。状态输出不能证明整棵目录都可删除。停止或回滚失败时保留跟踪记录，核实现场后再处置。

## 多库容器

请先按 `multidb/` 下的镜像说明备好本地镜像与 WSL Docker 环境。示例在仓库根的 PowerShell 中执行。

```powershell
$tool = '.\dushan-test\tools\test-resources\multidb-resources.ps1'
$dbs = @('postgresql', 'opengauss', 'kingbase', 'tidb', 'oceanbase', 'dm')
& $tool -Action start -Databases $dbs -MysqlBin $env:DUSHAN_TEST_MYSQL_BIN
try {
    $env:DUSHAN_BUSINESS_DATABASE_TARGETS = (Resolve-Path .\Temp\multidb\resources.json).Path
    & $tool -Action status -Databases $dbs
    # 在此运行读取本轮清单的定向测试
} finally {
    Remove-Item Env:DUSHAN_BUSINESS_DATABASE_TARGETS -ErrorAction SilentlyContinue
    & $tool -Action stop -Databases $dbs
}
```

- 每轮新建实例使用随机口令，服务参数和本机 `resources.json` 的连接 URL 配套。跟踪表 `containers.json` 保存各在用实例的 URL，用于复用和按子集重新发布。复用已运行实例时继续使用该实例创建时的身份。不要打印连接串、命令参数或容器环境。
- 只向回环地址发布端口。TiDB 首次连接先设置口令，再建库并用新口令查询。达梦通过镜像内的 `disql` 连接该实例执行最小查询。所有目标复验通过才发布请求的子集。
- 容器使用内存盘，停止后销毁。收到启动超时或无有效 ID 时，先按预分配名称回查 ID 并比对全部归属标签。只有归属正确才回滚，无法确认时保留现场并报错，不按名称直接删除。失败后须核实原运行标识和容器归属，确认无残留再重启。
