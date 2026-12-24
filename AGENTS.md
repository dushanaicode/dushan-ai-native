# DuShan-AI-Native 本地执行指南

从仓库根目录检查以下文件。按用户指定的组件或改动路径选择章节，多个清单可以同时存在。

| 清单文件 | 执行章节 | 检查范围 |
| --- | --- | --- |
| [dushan-backend/pyproject.toml](dushan-backend/pyproject.toml) | [后端](#后端) | Ruff、离线 pytest |
| [dushan-frontend/pnpm-workspace.yaml](dushan-frontend/pnpm-workspace.yaml) | [管理端](#管理端) | 前端检查、单测、生产构建 |
| [dushan-deskbase/Cargo.toml](dushan-deskbase/Cargo.toml) | [DeskBase](#deskbase) | 桌面端检查、单测 |
| [dushan-mall/package.json](dushan-mall/package.json) | [手机商城](#手机商城) | 类型、单测、网页与微信小程序构建 |
| [docker/app/compose.yaml](docker/app/compose.yaml) | [容器部署](#容器部署) | 服务状态、首次登录 |

- 每个 shell 代码块从仓库根目录开始。选择当前系统的命令，遇错即停。
- 只做检查时跳过建库、激活、启动和容器部署。按 [CI 的路径规则](.github/workflows/ci.yml)选测试，`docker/` 对应后端 `deployment` 分片。
- 启动服务用独立终端。报告实际访问地址、检查结果、未执行项和原因，隐去凭据。

## 后端

### 安装

使用 Python 3.12、Poetry 2.5.1 和 uv。确认 `python` 指向 3.12，退出其他虚拟环境。
完整离线测试需要 `database-domestic`。用 [锁文件](dushan-backend/poetry.lock)安装后端，再装 [测试工具](dushan-test/requirements.txt)。

```bash
cd dushan-backend
export POETRY_VIRTUALENVS_IN_PROJECT=true
poetry env use "$(command -v python)"
poetry check --lock
poetry install --only main,core,database-domestic --no-root --no-interaction
uv pip install --python .venv/bin/python -r ../dushan-test/requirements.txt
```

```powershell
Set-Location dushan-backend
$env:POETRY_VIRTUALENVS_IN_PROJECT = 'true'
poetry env use (Get-Command python.exe).Source
poetry check --lock
poetry install --only main,core,database-domestic --no-root --no-interaction
uv pip install --python .\.venv\Scripts\python.exe -r ..\dushan-test\requirements.txt
```

### 首次建库与激活

准备 MySQL 8.4 和单机 Redis，独占一个 Redis 逻辑库。已激活的实例直接进入[本地配置](#本地配置)。
只对新环境运行 [prepare.py](docker/prepare.py)。保留已有 `Temp/docker-runtime/`，不要覆盖或上传。
仅调试后端用以下源。联调管理端时将 `--origin` 改为实际前端源，例如 `http://127.0.0.1:5777`。

```bash
dushan-backend/.venv/bin/python docker/prepare.py --origin http://127.0.0.1:48080
```

```powershell
.\dushan-backend\.venv\Scripts\python.exe docker\prepare.py --origin http://127.0.0.1:48080
```

TiDB 部署前确认 `tidb_enable_check_constraint` 已开启，再导入建表脚本。安装后用 `SHOW CREATE TABLE` 核对交易三表共 23 条、AI 七表共 21 条 `CHECK` 约束，并在隔离库验证错误金额和非法接口策略版本被拒绝。

从仓库根目录用 `mysql` 客户端连接本次开发实例，指定 `--default-character-set=utf8mb4 --skip-reconnect`。
只在空库执行以下清单。逐条确认成功再继续，30 份基础 SQL 共建 109 张表。
AI 的 4 份脚本在 trade 之后安装，从源码运行时默认不加载，按[启用 AI 助手](#启用-ai-助手)打开。其他业务模块导入后须在 `modules.enabled` 启用对应模块及其依赖。全量导入后须包含 `crm`、`im`、`pay`、`product`、`trade`。启用的作业必须有对应处理器，否则调度启动校验失败。
支付与商城交易菜单初装仅所有者可用。三个支付作业和两个交易作业已启用。`DEMO` 和 `TRADE` 应用均停用、无渠道绑定，两个模拟付款按钮停用。
只装支付时可跳过交易目录并从启用清单移除 `trade`。全量安装须在 system、infra、member、pay、product 之后导入交易表和种子。

```sql
CREATE DATABASE dushan_native CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE dushan_native;
SOURCE dushan-backend/sql/mysql/system/00_module_system.sql
SOURCE dushan-backend/sql/mysql/system/01_system_data.sql
SOURCE dushan-backend/sql/mysql/system/02_system_dict_data.sql
SOURCE dushan-backend/sql/mysql/system/03_system_menu_data_system.sql
SOURCE dushan-backend/sql/mysql/infra/00_module_infra.sql
SOURCE dushan-backend/sql/mysql/infra/01_infra_data.sql
SOURCE dushan-backend/sql/mysql/infra/02_system_menu_data_infra.sql
SOURCE dushan-backend/sql/mysql/infra/03_infra_mq_data.sql
SOURCE dushan-backend/sql/mysql/member/00_module_member.sql
SOURCE dushan-backend/sql/mysql/member/01_member_data.sql
SOURCE dushan-backend/sql/mysql/member/02_system_dict_data_member.sql
SOURCE dushan-backend/sql/mysql/member/03_system_menu_data_member.sql
SOURCE dushan-backend/sql/mysql/crm/00_module_crm.sql
SOURCE dushan-backend/sql/mysql/crm/01_bpm_data.sql
SOURCE dushan-backend/sql/mysql/crm/02_system_dict_data_bpm.sql
SOURCE dushan-backend/sql/mysql/crm/03_system_menu_data_crm.sql
SOURCE dushan-backend/sql/mysql/im/00_module_im.sql
SOURCE dushan-backend/sql/mysql/im/01_im_data.sql
SOURCE dushan-backend/sql/mysql/im/03_system_menu_data_im.sql
SOURCE dushan-backend/sql/mysql/pay/00_module_pay.sql
SOURCE dushan-backend/sql/mysql/pay/01_pay_data.sql
SOURCE dushan-backend/sql/mysql/pay/03_system_menu_data_pay.sql
SOURCE dushan-backend/sql/mysql/product/00_module_product.sql
SOURCE dushan-backend/sql/mysql/product/03_system_menu_data_product.sql
SOURCE dushan-backend/sql/mysql/trade/00_module_trade.sql
SOURCE dushan-backend/sql/mysql/trade/01_trade_data.sql
SOURCE dushan-backend/sql/mysql/ai/00_module_ai.sql
SOURCE dushan-backend/sql/mysql/ai/01_ai_data.sql
SOURCE dushan-backend/sql/mysql/ai/02_system_dict_data_ai.sql
SOURCE dushan-backend/sql/mysql/ai/03_system_menu_data_ai.sql
```

激活方式二选一，只执行一次。

1. **MySQL 脚本**。在同一连接用 `SOURCE Temp/docker-runtime/bootstrap-sql/mysql_999_deployment_credentials.sql` 执行完整文件。
   客户端须支持 `DELIMITER`，账号须能读写业务表、创建临时表及创建、调用和删除存储过程。不要打印脚本中的 `CALL` 参数。
2. **七种方言通用执行器**。其他方言先导入[对应目录](dushan-backend/sql/)的基础 SQL，再替换下方的 `mysql`。
   设置 `DUSHAN_BOOTSTRAP_DB_URL`，或分别设置 `DUSHAN_BOOTSTRAP_DB_HOST`、`DUSHAN_BOOTSTRAP_DB_PORT`、`DUSHAN_BOOTSTRAP_DB_USER`、`DUSHAN_BOOTSTRAP_DB_PASSWORD` 和 `DUSHAN_BOOTSTRAP_DB_NAME`。
   两组变量不能混用。显式提供端口和非空密码，仅达梦可省略库名。

```bash
dushan-backend/.venv/bin/python docker/prepare.py bootstrap --dialect mysql
```

```powershell
.\dushan-backend\.venv\Scripts\python.exe docker\prepare.py bootstrap --dialect mysql
```

执行器返回 `code=BOOTSTRAP_COMMITTED` 表示已提交。断连或结果为 `unknown` 时先核实原事务与终态，禁止直接重跑。

### 本地配置

在 `dushan-backend/` 新建 Git 忽略的 `application-local.yaml`。后端读取 [application.yaml](dushan-backend/application.yaml) 和环境覆盖，不读取 `.env`。
替换示例中的连接信息和三个密钥，每个密钥独立随机生成，至少 32 字节。按实际客户端保留来源。
以下 HTTP 与 Cookie 设置仅用于本机回环调试。Redis 有密码时替换 `null`。
仅在隔离的模拟开发库，将下方 `config.models.pay` 整段替换为 [模拟配置](dushan-test/module_pay/contracts/local-config.json) 并在首次启动前执行 [模拟按钮脚本](dushan-test/module_pay/contracts/dev-activation.sql)。登录后显式启用 `DEMO`，绑定 `MOCK` 和 `LOCAL_MOCK`，再启用该渠道。生产初始化禁止执行模拟脚本。

```yaml
modules:
  enabled: [framework, system, infra, member, crm, im, pay, product, trade]  # AI 按下文单独启用

config:
  models:
    database:
      enabled: true
      dynamic_enabled: true
      id_strategy: snowflake
      snowflake_machine_id: 1
      sources:
        - name: primary
          role: primary
          weight: 1
          pool: null
          tls: null
          url: "mysql+aiomysql://<mysql_user>:<mysql_password>@127.0.0.1:3306/dushan_native"
    cache:
      enabled: true
      host: 127.0.0.1
      port: 6379
      password: null
      clients:
        - { name: default, db: 0 }
    security:
      enabled: true
    data_permission:
      enabled: true
    protection:
      enabled: true
    pay:
      mode: dev
      mock_enabled: false
      credentials: []
      callback_origin: null
      connect_timeout_seconds: 3
      read_timeout_seconds: 5
      write_timeout_seconds: 5
      pool_timeout_seconds: 2
      total_timeout_seconds: 12
      max_body_bytes: 65536
      max_connections: 16
      crypto_concurrency: 4
      scan_batch_size: 50
      lease_seconds: 60
      query_backoff_minutes: [1, 3, 5, 10, 30]
      notice_backoff_minutes: [1, 5, 15, 60, 360]
    im:
      ws_mode: direct # 改用 gateway 时须在此配置段提供独立的 gateway_token 和 signing_secret
    websocket:
      enabled: true
      transport: local # 仅限单 worker
      allowed_origins: ["http://127.0.0.1:5777"] # 联调时填写实际管理端来源
    captcha:
      enabled: false # 验证公开验证码图片接口时改为 true（依赖 cache.enabled: true）
    job:
      enabled: true # 任务调度依赖 Redis（cache.enabled: true）
      owner_enabled: true # 仅在一个单 worker 调度进程中开启
    system:
      refresh_cookie_secure: false # 仅限本机回环 HTTP 调试；生产须保持 true
      allowed_origins:
        - "http://127.0.0.1:48080"
        - "http://127.0.0.1:5777"
        - "http://tauri.localhost"
      workload_credential: "<独立随机密钥，至少 32 字节>"
      message_signing_key: "<独立随机密钥，至少 32 字节>"
      sms_callback_token: "<独立随机密钥，至少 32 字节>"
    member_auth:
      refresh_cookie_secure: false
```

### 启动与验证

```bash
cd dushan-backend
.venv/bin/python app.py
```

```powershell
Set-Location dushan-backend
.\.venv\Scripts\python.exe app.py
```

- 访问 `GET http://127.0.0.1:48080/health`，确认 HTTP 200 和 `data.status` 为 `ready`。
- 先按[管理端](#管理端)启动页面，再用 `Temp/docker-runtime/credentials.json` 的 `admin_username` 与 `admin` 登录，按提示改密。
- 仅调试 API 时，首次向 `POST /admin-api/system/auth/login` 提交 `username`、`password` 和不同于初始密码的 `newPassword`，确认 `code` 为 0。
- 验证文件上传时，用管理端身份向 `POST /admin-api/infra/file/upload` 提交表单 `file` 和 `visibility=public`，匿名读取返回的图片地址。
- 验证滑块时启用 `config.models.captcha.enabled` 并重启。检查 `GET /admin-api/system/captcha/config`，再向 `POST /admin-api/system/captcha/get` 提交 `{"purpose":"login"}`，确认返回原图和滑块。

### 写后端代码的规矩

样板是 [module_product](dushan-backend/module_product/)，每个模块都是这个结构：

```text
module_<模块>/
├── module.toml     # 模块名、依赖的模块、扫描目录、路由入口
├── router.py       # 汇总路由
├── controller/     # admin/ 给员工，app/ 给会员：校验参数、检查权限
├── service/        # 业务规则与事务
├── dal/            # 数据对象与查询
├── definitions/    # 常量、枚举、错误码、多语言文案
└── api/、spi/      # 给其他模块调用或扩展的接口，按需建立
```

- 先找同类模块照着写，不引入新的架构和依赖。
- 每个接口都要声明谁能用。员工接口写明权限码；会员的私有接口只能读写本人的数据，照 [order_controller.py](dushan-backend/module_trade/controller/app/order_controller.py) 写。
- 参数和配置有问题就直接报错，不用默认值掩盖。
- 模块之间只走 `api/`、`spi/`，不直接用别的模块的 `service`、`dal`，依赖写进 `module.toml`。
- 改表先改数据对象，再同步七种数据库的建表脚本；菜单和按钮的初始数据单独维护。
- 改了行为就补测试，并如实说明哪些没跑。

### 新建业务模块

照上面的结构写，模块名用小写英文，下面以 `<模块>` 表示。

1. 建好表，在「基础设施 → 代码生成」导入，预览后下载。下载的是骨架：只有业务文件，建表脚本不带检查约束和索引，仅供参考。
2. 后端放到 `dushan-backend/module_<模块>/`，补上 `module.toml`、`pyproject.toml`、`router.py` 和各级 `__init__.py`。
3. 登记新模块，缺一处就加载不到或测不到：
   - `dushan-backend/pyproject.toml`：路径依赖和 `known-first-party`，再更新锁文件并重新安装。
   - `application.yaml` 的 `modules.packages` 决定允许加载哪些包，`application-local.yaml` 的 `modules.enabled` 决定这次启动哪些模块，两处都要加。
   - `dushan-test/pytest.ini` 的 `testpaths`，以及 `.github/workflows/ci.yml` 的路径和分片。
4. 改生成的代码：写接口同时声明查询和动作两个权限；编号、状态、时间这类由服务端决定的字段，从新增和修改的入参里去掉；归还、审核这类动作单独做接口。
5. 建表脚本放 `dushan-backend/sql/<数据库>/<模块>/`，菜单数据单独一份，删掉没有对应接口的按钮。
6. 前端放到 `dushan-frontend/apps/web-ele/src/` 的 `api/<模块>/` 和 `views/<模块>/`。会员桌面端也要用时，看[桌面端接入说明](dushan-deskbase/docs/backend-module.md)。
7. 让 AI 助手能用：
   - 在 `module_ai/resources/tool_catalog.json` 登记每个员工接口。没登记的显示为“未评估”，按写操作对待。
   - 新字段的中英文名加到 `module_ai/definitions/i18n/`，状态字段在说明里写上枚举名。
   - 同步 `dushan-test/module_ai/foundation/test_catalog_resource.py` 里的接口总数。
   - 重启后，在「AI 助手 → 接口权限」里开放。
8. 跑新模块的测试、`module_ai/foundation`、`module_ai/tool`、Ruff 和前端类型检查，再到浏览器里把增删改查走一遍。

### 离线检查

无需外部 MySQL 或 Redis。清除指向外部测试资源的变量。
按改动在 pytest 命令末尾追加 `server`、`framework`、`module_system`、`module_infra`、`module_member`、`module_crm`、`module_im`、`module_pay`、`module_product`、`module_trade`、`module_ai`、`deployment` 或具体路径。省略路径会运行 [全部离线分片](dushan-test/pytest.ini)。
`deployment` 还需 pwsh（Windows 也可用 powershell）、Git、bash、sh、grep 和支持 `--posix` 的 awk。Linux 使用 gawk，Windows 使用 Git Bash。
为每次测试使用独立的临时目录。以下命令假定 `Temp/local-check` 未被其他任务占用。

```bash
export TEMP="$PWD/Temp/local-check"
mkdir -p "$TEMP"
export TMP="$TEMP" TMPDIR="$TEMP" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
cd dushan-backend
.venv/bin/ruff check --cache-dir "$TEMP/ruff" .
.venv/bin/ruff format --check --cache-dir "$TEMP/ruff" .
cd ..
cd dushan-test
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ../dushan-backend/.venv/bin/python -B -m pytest -p pytest_asyncio.plugin -c pytest.ini -m "not smoke" --basetemp "$TEMP/fixtures" -o "cache_dir=$TEMP/cache"
```

```powershell
$env:TEMP = $env:TMP = $env:TMPDIR = (Join-Path $PWD 'Temp\local-check')
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
Set-Location dushan-backend
.\.venv\Scripts\ruff.exe check --cache-dir "$env:TEMP\ruff" .
.\.venv\Scripts\ruff.exe format --check --cache-dir "$env:TEMP\ruff" .
Set-Location ..\dushan-test
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
..\dushan-backend\.venv\Scripts\python.exe -B -m pytest -p pytest_asyncio.plugin -c pytest.ini -m "not smoke" --basetemp "$env:TEMP\fixtures" -o "cache_dir=$env:TEMP/cache"
```

外部集成测试按 [CONTRIBUTING.md](CONTRIBUTING.md#本地开发与提交前验证) 使用受管资源。

## 管理端

使用 Node.js 24 和 pnpm 10.33.4。检查 [开发配置](dushan-frontend/apps/web-ele/.env.development) 的 `VITE_PORT` 与 `VITE_API_PROXY_TARGET`。
默认访问 `http://127.0.0.1:5777`，代理目标为 `http://127.0.0.1:48080`。后端未开启 WebSocket 时将 `VITE_WEBSOCKET_ENABLED` 设为 `false`。
先安装，按需检查与构建。启动时在独立终端运行最后一行。

```bash
cd dushan-frontend
pnpm install --frozen-lockfile
TURBO_CONCURRENCY=2 pnpm run check
pnpm run build:ele
pnpm run dev:ele
```

```powershell
Set-Location dushan-frontend
pnpm.cmd install --frozen-lockfile
$env:TURBO_CONCURRENCY = '2'
pnpm.cmd run check
pnpm.cmd run build:ele
pnpm.cmd run dev:ele
```

- 安装时会在 `.git/hooks` 装上提交前检查。只想跑起来、不提交代码时，安装前先设环境变量 `CI=true`。
- 端口被占用时前后端一起改，例如后端用 `48081`、管理端用 `5778`：在 `application-local.yaml` 设 `server.port: 48081`，把 `system` 和 `websocket` 的 `allowed_origins` 都换成 `http://127.0.0.1:5778`；启动管理端用 `VITE_API_PROXY_TARGET=http://127.0.0.1:48081 pnpm run dev:ele --port 5778`，PowerShell 先单独设置这个环境变量。

## DeskBase

先读 [桌面端 AGENTS.md](dushan-deskbase/AGENTS.md) 和 [README](dushan-deskbase/README.md)。使用 Windows、WebView2、C++ 生成工具、Rust stable ≥ 1.98、Node.js 24、pnpm 11.16.0。
在 PowerShell 加载隔离环境。启动时在同一环境单独运行最后一行，用[会员账号](dushan-deskbase/docs/server.md)登录。
连哪个后端写在 `dushan-deskbase/config.toml` 的 `server.url` 里，默认 `http://127.0.0.1:48080`。后端用 Docker 部署时，启动前设 `$env:DESKBASE__SERVER__URL = 'http://localhost:18080'`，不用改文件。

```powershell
Set-Location dushan-deskbase
$paths = node scripts/environment.mjs | ConvertFrom-Json
$paths.PSObject.Properties | ForEach-Object { Set-Item -Path "Env:$($_.Name)" -Value $_.Value }
pnpm.cmd install --frozen-lockfile
pnpm.cmd run check
pnpm.cmd run test
pnpm.cmd run dev
```

## 手机商城

在 Node.js 24、pnpm 10.33.4 环境中，显式设置 `VITE_API_ORIGIN` 为后端源（不带路径和末尾斜线）。开发网页通过 Vite 代理 `/app-api`，正式构建直接使用该源。地址地区数据来自仓库内 `area.csv`，请保留原目录结构。

```sh
cd dushan-mall
pnpm install --frozen-lockfile
pnpm run typecheck
pnpm run test
pnpm run build:h5
pnpm run build:mp-weixin
```

微信构建检查单包大小和脚本。联验仅在隔离环境启用模拟渠道，会员端不得调用员工接口。账号配置、域名与真机检查见 [商城说明](dushan-mall/README.md)。

## 容器部署

使用 Docker Engine、Compose v2.20 或更高，以及 Python 3.12。会占用本机端口 18080、13306、16379，冲突时按[换端口](docs/getting-started.md#端口被占用)处理。
Ubuntu 和 WSL 用 `sudo apt install -y python3-bcrypt python3-yaml` 安装两个包，并把 `python` 换成 `python3`。
从仓库根目录执行。前两行只在首次部署且 `Temp/docker-runtime/` 不存在时运行。

```bash
python -m pip install bcrypt PyYAML
python docker/prepare.py --origin http://localhost:18080
docker compose -f docker/app/compose.yaml up -d --build
docker compose -f docker/app/compose.yaml ps
```

一键部署加载全部业务模块和 AI 助手。支付生成 `mode: prod`、`mock_enabled: false`、`credentials: []`、`callback_origin: null` 的无商户配置。商城交易默认停收。生产环境不要导入模拟按钮脚本。
空 MySQL 卷会自动完成初始化与激活。不要重复导入 SQL。打开 `http://localhost:18080` 并按[首次登录步骤](#启动与验证)改密。

### 启用商城交易

1. 空库按上面的顺序安装并激活。已有库请先备份并验证恢复，停写后核对库存占用、商品交付方式和支付历史，单独迁移，禁止重跑空库脚本。缺少占用量的旧库只有确认无占用后才可回填 0。缺少交付方式的商品须由所有者逐项确认，映射不全时停止迁移。保留已有 `DEMO` 记录。
2. 全量启动后确认 `/health` 返回 `ready`，`TRADE` 通知消费者已装配。仅在一个单 worker 进程开启 `job.owner_enabled`。核对 `pay.order.sync`、`pay.refund.sync`、`pay.notice.dispatch` 和 `trade.order.reconcile` 每分钟执行，`trade.order.receive` 每小时执行。
3. 在基础设施参数中核对自动确认收货天数 `trade.auto_receive_days`（初值 14）和自助退款天数 `trade.self_refund_days`（初值 7），均限 1–90 的整数。商品需明确交付方式、正价且有可售库存。按职责授权订单、履约和退款审核，出款还需支付权限。
4. 为 `config.models.pay` 配置正式商户凭据与 HTTPS 回调地址，重启并核验。在支付管理中为 `TRADE` 绑定、启用有效渠道，最后启用 `TRADE` 应用。仅隔离开发库可使用上面的模拟配置、模拟按钮和 `MOCK` 渠道。停收时先停用应用，保留消费者与作业直至在途订单和退款核清。

### 启用 AI 助手

**Docker 部署已经带上 AI 助手**，主密钥在首次准备时自动生成，存放在 `Temp/docker-runtime/secrets/ai.env`，初始为只读。登录管理端后做三步：

1. 打开「AI 助手 → 供应商与模型」，登记供应商地址和密钥，再登记模型，分别启用。支持 OpenAI 兼容的对话接口。
2. 打开「AI 助手 → 接口权限」，点「一键设为只读（推荐）」，核对后保存。
3. 点右上角的 AI 图标，问一句“现在有几个部门？”，能答出来就好了。

需要它改数据时，在「基础设施 → 配置管理」把 `ai.mode` 改成 `read_write`，再到「接口权限」逐个勾选要开放的写接口并确认保存。员工能让 AI 做的事不会超出本人权限和数据范围，每次写入都要本人批准。

**从源码运行时默认不加载 AI 模块**，先补两处配置，再重启后端，然后做上面三步：

1. 生成主密钥，只设置到当前进程的环境变量，不会显示出来：

   ```bash
   export NATIVE_AI_ACTIVE_KID=v1
   export NATIVE_AI_MASTER_KEYS="$(python -B -c "import base64,json,secrets; print(json.dumps({'v1':base64.b64encode(secrets.token_bytes(32)).decode('ascii')}))")"
   ```

   ```powershell
   $env:NATIVE_AI_ACTIVE_KID = 'v1'
   $env:NATIVE_AI_MASTER_KEYS = python -B -c "import base64,json,secrets; print(json.dumps({'v1':base64.b64encode(secrets.token_bytes(32)).decode('ascii')}))"
   ```

2. 在 `application-local.yaml` 的 `modules.enabled` 末尾加入 `ai`，在 `config.models` 下加入：

   ```yaml
   ai:
     enabled: true
     private_origins: [] # 模型在内网时，填写它的完整来源
   ```

主密钥用来加密供应商密钥。所有后端实例用同一组值，重启时不要重新生成，也不要写进仓库或日志。**请单独备份，丢了就只能重新录入供应商密钥。**

临时停用时，把「配置管理」里的 `ai.enabled` 关掉。

## 通用规则

- 不提交 `.env`、`application-local.yaml`、`Temp/` 或凭据。不要在回复、截图或日志中披露密码和令牌。
- 只运行与改动相关的测试。用户明确要求全量检查时执行全部对应分片。
- 不强推。
