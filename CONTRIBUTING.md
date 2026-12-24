# 参与贡献（Contributing Guide）

感谢你关注并参与 `dushan-ai-native`。本项目是面向单组织自托管部署的全栈应用底座。提交问题、建议或代码前，请先阅读本指南。

## 行为准则与安全边界

- **行为准则**：所有社区互动与贡献均须遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- **安全漏洞**：**请勿通过公开 Issue、PR 或 Discussions 披露安全问题**，请按 [SECURITY.md](SECURITY.md) 使用 GitHub 私密漏洞报告提交。
- **禁止敏感材料**：在公开 Issue、PR、评论、截图与日志中，严禁贴出真实密钥、访问令牌、私钥、个人信息、内网地址或生产数据。

## 仓库目录概览

| 目录 | 职责 | 关键说明 |
| --- | --- | --- |
| `dushan-backend/` | 异步后端（Python 3.12 · FastAPI · SQLAlchemy 2.0） | 包含 `framework`、`module_system`、`module_infra`、`module_member`、`module_crm`、`module_im`、`module_pay`、`module_product`、`module_trade`、`module_ai`、`server` 与七方言 `sql/` |
| `dushan-frontend/` | Web 管理端（Vue 3 · TypeScript · Element Plus） | 主应用为 `apps/web-ele/`，详见 [dushan-frontend/README.md](dushan-frontend/README.md) |
| `dushan-deskbase/` | 会员桌面客户端（Rust · Tauri 2 · React 19） | 专属开发与分层规则见 [dushan-deskbase/CONTRIBUTING.md](dushan-deskbase/CONTRIBUTING.md) |
| `dushan-mall/` | 手机商城（uni-app · Vue 3 · TypeScript） | 一套代码构建手机网页和微信小程序，详见 [dushan-mall/README.md](dushan-mall/README.md) |
| `dushan-gateway/` | 可选的实时网关（Rust · Axum） | 只负责推送实时通知，详见 [dushan-gateway/README.md](dushan-gateway/README.md) |
| `docker/` | 凭据引导与容器编排 | `docker/prepare.py` 与 Docker Compose 编排文件 |
| `dushan-test/` | 单元、部署与前端测试套件 | `pytest.ini`、`run-tests.ps1`、`frontend/vitest.config.mjs` |

## 提 Issue 与 PR 的基本方式

- 错字修正、文档完善或边界清晰的小缺陷，可直接提交 Pull Request。
- 新功能或较大范围改动，建议先开 Feature Request Issue 或在 GitHub Discussions（公开且启用后可用）讨论方案，达成一致后再实现。
- 每个 PR 尽量聚焦单一主题，避免把不相关的子项目或大面积格式化改动混在同一提交里。

## 本地开发与提交前验证

仓库当前不在 GitHub 上自动运行检查，以本地结果为准。[CI 配置](.github/workflows/ci.yml)列出了各部分的检查命令和路径范围，可对照执行。提 PR 前请针对改动涉及的子项目在本地跑完对应检查。

### 1. 后端（`dushan-backend/` 与 `dushan-test/`）

按 [AGENTS.md 的后端清单](AGENTS.md#后端)安装依赖、首次激活数据库并启动服务。提交前执行其中的 [Ruff 和离线测试](AGENTS.md#离线检查)。

外部数据库测试必须使用[受管工具](dushan-test/tools/test-resources/README.md)发布的本轮清单和同实例运行标记（`run_id`、`instance_id`）。仅提供名称和 URL 会被拒绝。未提供资源时，依赖它的用例可跳过。显式空值或无效配置会直接失败。

- 单机 `test-resources.ps1` 要求 MySQL 8.4 的 `mysqld.exe`、`mysqladmin.exe` 和 `mysql.exe` 位于同一目录。系统测试用 `DUSHAN_SYSTEM_RESOURCES` 传入 `resources.json` 的路径，框架测试用 `DUSHAN_DATABASE_TEST_URLS` 传入其中的 `database_test_urls` 数组（JSON 文本）。
- 安全模块双进程测试的 `DUSHAN_SECURITY_MYSQL` 取单机清单中一个完整的 MySQL 目标对象（JSON 文本），不要传数组、路径或单独的 URL。同时设置上述数据库数组供脚本获取租约。`cached=True` 还需 `DUSHAN_SECURITY_TEST_REDIS`。
- 框架测试使用受管数据库或缓存时，只能通过 `dushan-test/` 下的 `run-tests.ps1`、`run-database-tests.ps1` 或 `run-cache-tests.ps1` 运行。脚本持有租约直至测试进程退出。受管 Redis 目标（`DUSHAN_CACHE_TEST_REDIS` 或 `-RedisFile`）须保留 `resource_root` 和 `run_id`，不能绕过脚本直接运行 pytest。
- `DUSHAN_MQ_TARGETS` 只接受含 `rabbitmq`（带主机的 AMQP/AMQPS 地址）或 `kafka`（非空地址数组）的非空 JSON 对象，未配置的后端跳过。PostgreSQL 复制测试仅在 `DUSHAN_PG_REPLICATION_PRIMARY_URL` 和 `DUSHAN_PG_REPLICATION_REPLICA_URL` 均未设置时跳过，否则两项都须指定 PostgreSQL 驱动和库名。
- 多库业务测试用 `DUSHAN_BUSINESS_DATABASE_TARGETS` 传入 `multidb-resources.ps1` 发布的 `resources.json` 路径，并保留同目录的 `containers.json` 跟踪表。
- 两个入口须使用不同的本机专用资源根，默认分别为 `Temp/test-resources/` 和 `Temp/multidb/`。清单和跟踪表含临时连接凭据，不得上传、提交或附在诊断中。旧目录请先核实归属，勿自行补写标记。

验证 MinIO 时请使用专用测试环境，授予测试身份创建和删除测试桶、管理桶标签、启用版本控制、列举版本及按版本清理对象和删除标记的权限。

### 2. Web 管理端（`dushan-frontend/`）

按 [AGENTS.md 的管理端清单](AGENTS.md#管理端)安装依赖、启动开发服务器并执行检查和生产构建。

### 3. 桌面客户端（`dushan-deskbase/`）

按 [AGENTS.md 的 DeskBase 清单](AGENTS.md#deskbase)安装依赖、启动开发窗口并运行检查和单元测试。

桌面端的分层边界、命名与依赖准入细则见 [dushan-deskbase/CONTRIBUTING.md](dushan-deskbase/CONTRIBUTING.md)。

### 4. 手机商城（`dushan-mall/`）

按 [AGENTS.md 的手机商城清单](AGENTS.md#手机商城)安装依赖，运行类型检查、单元测试和两端构建。

### 5. 实时网关（`dushan-gateway/`）

按 [dushan-gateway/README.md](dushan-gateway/README.md) 开头的四条命令检查格式、Clippy、测试和构建。

## 提交信息与代码规范

- 推荐遵循约定式提交（Conventional Commits）：`类型(可选范围): 简短摘要`，例如：
  - `feat(backend): 支持指定导出字段校验`
  - `fix(deskbase): 站内信列表加载失败后支持重试`
  - `docs: 更新贡献指南中的本地检查命令`
- 常用类型：`feat`、`fix`、`docs`、`refactor`、`test`、`perf`、`style`、`build`、`ci`、`chore`、`revert`。
- 提交作者仅署贡献者本人，不附加 AI 共同作者署名（`Co-authored-by`）。允许合理使用 AI 辅助开发，但贡献者须理解全部改动、完成本地实测，并在 PR 模板中如实声明贡献来源，不得粘贴私有对话记录。
- 请勿提交 `.env`、真实凭据、私钥或本地临时目录（如 `Temp/`）。
- 变更日志约定见 [CHANGELOG.md](CHANGELOG.md)。

## 贡献的授权

提交贡献（包括合并请求和补丁）即表示你同意以 [MIT 许可证](LICENSE) 提供你的贡献。

提交 Pull Request 时，请在 PR 模板中勾选对应的贡献许可确认项。
