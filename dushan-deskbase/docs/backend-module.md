# 接入一个 ai-native 后端模块

这份指南带你把 `dushan-ai-native` 的一个会员端（`/app-api/*`）后端业务模块接进 Dushan DeskBase 桌面端。写操作、头像上传与在线设备管理参考个人中心模块（`profile`），带未读轮询与桌面通知参考「站内信（`inbox`）」，最精简的远端分页与详情查询模块参考「通知公告（`announcement`）」。

`docker/prepare.py` 为新部署生成的 Docker 配置默认放行两个 DeskBase 来源。手写后端配置时，请按[连接 ai-native 服务器](server.md)将对应平台的来源加入 `system.allowed_origins`。

业务模块里只放和远端服务通信的逻辑，登录态、Bearer 令牌、自动续期和错误码映射都交给共享的 [deskbase-backend](../crates/backend/src/lib.rs)，不要在业务模块里自己拼 `reqwest::Client` 或存令牌。

## 1. 确认后端接口

先在 `dushan-ai-native` 里核对目标控制器的路由前缀、HTTP 方法、请求/响应字段和路由策略。DeskBase 走会员认证域，只能对接挂载在 `/app-api/*` 下的控制器（不要调用 `/admin-api/*`）。以 `dushan-ai-native` 后端目录里已落地的会员个人中心（`module_member/controller/app/user/app_member_user_controller.py`）和积分记录分页（`module_member/controller/app/point/app_member_point_record_controller.py`）为例：

| 用途 | 方法与路径（去掉 `/app-api` 前缀） | 参数 / 请求体 | 返回 `data` 结构 | 后端路由策略 |
|---|---|---|---|---|
| 当前会员资料 | `GET /member/user/get` | 无 | `AppMemberUserInfoRespVO` | `@RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)` |
| 修改会员资料 | `PUT /member/user/update` | `AppMemberUserUpdateReqVO` | `bool` | 同上 |
| 积分记录分页 | `GET /member/point/record/page` | `page`、`pageSize` 等查询参数 | `PageResult[AppMemberPointRecordRespVO]`（`{ items, total }`） | 同上 |

几点容易踩坑的约定：

- 后端统一返回 `{ code, data, message }` 信封，字段按 camelCase 序列化；`BackendClient::request_json` 会自动校验 `code == 0` 并解包 `data`，业务模块直接反序列化 `data` 对应的结构体即可。
- 雪花 ID 字段（如 `AppMemberUserInfoRespVO.id`）后端按字符串返回，Rust 和 TS 统一用 `String` / `string`，不要转数字。
- 分页总数在后端是整数，Rust 侧用 `u32` 或给 `u64`/`i64` 标 `#[ts(type = "number")]`，避免 `ts-rs` 生成 TS `bigint`。
- 会员端接口不走管理后台 RBAC 权限码，确认目标路由声明了 `@RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)` 即可；第 3 步在前端清单顶层声明 `requiresServerAuth: true`。

## 2. 建 crate 并依赖 `deskbase-backend`

在 `crates/` 下新建 `crates/module-<id>/`，包名必须叫 `deskbase-module-<id>`（结构检查会按目录名校验）。写操作与 multipart 上传看 `profile`，最小远端查询模块看 `announcement`：

- [crates/module-profile/Cargo.toml](../crates/module-profile/Cargo.toml)、[crates/module-profile/src/lib.rs](../crates/module-profile/src/lib.rs)（调用 `/app-api/member/*` 与 `/app-api/infra/file/avatar-upload`）
- [crates/module-announcement/Cargo.toml](../crates/module-announcement/Cargo.toml)、[crates/module-announcement/src/lib.rs](../crates/module-announcement/src/lib.rs)（调用 `/app-api/system/announcement/*`，最小查询模块示例）

核心要点：

1. **依赖方向**：业务模块只能依赖 `deskbase-framework`、`deskbase-backend` 和 `deskbase-module-account`，不能依赖 `tauri` 或其他业务模块。
2. **模块声明（`DECLARATION`）**：在 `lib.rs` 导出 `pub const DECLARATION: ModuleDeclaration`，把 `dependencies` 设为 `&["account", "server"]`、`core` 设为 `false`。纯对接远端接口、不建本地表的模块把 `migrations`、`permissions`、`error_codes` 等切片留空即可。
3. **服务实现**：业务服务（如 `ProfileService`、`AnnouncementService`）持有 `Arc<BackendClient>` 并实现 `Module` trait（`start` / `stop` 不做网络请求，避免离线阻塞启动）。
4. **参数校验与发请求**：
   - 发请求前先校验入参（如 `page >= 1`、`1 <= page_size <= 100`、`id` 非空纯数字），非法直接返回 `AppError::new(INPUT_INVALID).with_param("path", "...")`；
   - 查询参数用 `reqwest::Url` 编码，不要手拼字符串；
   - 通过 `self.backend.request_json::<Req, Resp>(Method::GET, &path, None).await` 发起调用。路径传 `/app-api` 之后的相对路径（如 `/member/user/get`、`/member/point/record/page?...`），`BackendClient` 会拼到 `{server_url}/app-api{path}` 并自动附带 `Authorization: Bearer ...`，令牌失效时单飞续期并重试一次，出错直接返回统一的 `backend.*` 错误码；
   - 以 `ProfileService::update` 和 `upload_avatar` 为例，资料写入成功后，用发起写入时的会话 ID 调用 `self.fetch_and_sync_profile(expected_session_id).await`，从 `/member/user/get` 重新拉取资料。核对会员 ID 并校验资料后，仅在发起会话仍处于活动状态时更新其 `user` 快照。`ProfileWriteResult::Synced` 表示写入和同步均成功，`RefreshFailed` 表示写入已提交，但刷新失败。
5. **TS 导出类型**：所有 IPC 入参和出参结构体派生 `ts_rs::TS` 并标 `#[serde(rename_all = "camelCase")]`，入参额外加 `deny_unknown_fields`。

## 3. 声明命令和登录门槛

把服务方法暴露成 Tauri IPC 命令，并在前端清单里声明该模块要求已登录服务器：

1. **宿主命令适配**：每个命令单独建一个很薄的适配文件，统一走 `ipc::execute`（它负责模块启用检查、本地登录态校验、traceId 和错误转换），不要绕开它：
   - [src-tauri/src/commands/profile_get.rs](../src-tauri/src/commands/profile_get.rs)、[src-tauri/src/commands/profile_update.rs](../src-tauri/src/commands/profile_update.rs)
   - [src-tauri/src/commands/announcement_page.rs](../src-tauri/src/commands/announcement_page.rs)、[src-tauri/src/commands/announcement_get.rs](../src-tauri/src/commands/announcement_get.rs)（最小查询命令示例）
2. **登记命令与合同**：
   - 在 [src-tauri/src/commands/list.rs](../src-tauri/src/commands/list.rs) 按 `[normal] execute <命令名>(<入参>) => <出参>` 登记（例如 `profile_get() => UserProfile`、`profile_update(ProfileUpdateInput) => ProfileWriteResult`）；
   - 在 [src-tauri/src/contract.rs](../src-tauri/src/contract.rs) `pub use` 新模块导出的入参和出参类型，这样 `pnpm generate` 才会生成 TS 类型和命令封装。
3. **前端清单声明服务器登录要求**：在模块清单顶层写上 `requiresServerAuth: true`（例如 [src/modules/profile/manifest.ts](../src/modules/profile/manifest.ts)、[src/modules/announcement/manifest.ts](../src/modules/announcement/manifest.ts)），并登记 `nav` 与懒加载 `routes`：
   - `nav`、`ModuleGate`、设置目录、命令面板、顶栏小部件、工作台面板和文件接入目标等消费点都会读取 `requiresServerAuth`；仅当当前已连接服务器会员会话（`VisibilityAuth.serverConnected === true`）时才显示入口并放行路由，未连接或 `server` 模块未启用时隐藏入口、直达路由返回 403。
   - 没声明 `requiresServerAuth` 的本机模块完全不受影响。
   - **前端过滤只管界面可见性，不替代服务端鉴权**：后端接口的 `@RoutePolicy(domain="member", ...)` 仍是最终防线，未登录或无权调用会被 `deskbase-backend` 映射成 `backend.auth.session_expired` / `backend.auth.permission_denied`。

## 4. 写前端页面

在 `src/modules/<id>/` 下写页面组件，资料表单与上传交互参考 [src/modules/profile/profile-info-tab.tsx](../src/modules/profile/profile-info-tab.tsx)，列表分页与详情弹窗参考 [src/modules/announcement/announcement-page.tsx](../src/modules/announcement/announcement-page.tsx)：

- **调用生成的 IPC 函数**：运行 `pnpm generate` 后，直接从 `@/lib/generated/commands` 导入生成的函数（如 `profileGet`、`profileUpdate`），从 `@/lib/generated/` 导入对应类型，用 TanStack Query 的 `useQuery` / `useMutation` 管理加载、刷新和提交。资料或头像写入的 `onSuccess` 回调先用 `isCurrentServerSession` 核对发起时的 `sessionId`，会话已切换或退出就直接返回。若状态为 `synced`，更新该会话的资料缓存并调用 `refreshServerSession`。若为 `refreshFailed`，提示写入已成功、刷新失败，重试时只拉取资料。
- **使用 `@/kit` 组件**：页面按需组合 `PageHeader`、`Input`、`DataTable`、`Badge`、`Pagination`、`Dialog`（内含 `DialogTitle`）、`EmptyState`、`ScrollArea` 等组件，报错用 `@/core/ipc-error` 的 `IpcErrorMessage`。
- **注意几条硬检查**：不要写原生 `<table>` / `<dialog>` / `<select>`，不要写散装 `overflow-auto` / `overflow-scroll`（滚动容器一律用 `ScrollArea`），也不要绕过 `@/kit` 公共出口导入内部文件；页面只允许导入 `lib` / `kit` / `core` 层，不能反向导入 `shell`、`app` 或其他模块。

## 5. 写测试

前后端各补一组短小、不依赖外部服务器的单元测试：

- **Rust 单元测试**：参考 [crates/module-profile/src/tests.rs](../crates/module-profile/src/tests.rs) 与 [crates/module-announcement/src/tests.rs](../crates/module-announcement/src/tests.rs)。用 `tokio::net::TcpListener` 在 `127.0.0.1:0` 起一个本地模拟 HTTP 服务，搭配 `MemoryCredentials` 构造 `BackendClient` 并 `login`，覆盖四件事：
  1. 正常查询/写入路径、查询参数或 JSON 请求体与响应字段反序列化；
  2. 资料写入成功后只更新发起会话的快照，区分同步成功（`Synced`）与写后刷新失败（`RefreshFailed`）；
  3. 后端业务错误与未登录态（`SESSION_EXPIRED`）的错误码透传；
  4. 非法参数在发请求前就被拦截返回 `INPUT_INVALID`。
- **前端单元测试**：参考 [src/modules/profile/profile-page.test.tsx](../src/modules/profile/profile-page.test.tsx) 与 [src/modules/announcement/announcement-page.test.tsx](../src/modules/announcement/announcement-page.test.tsx)。用 `mockIpc` 和 `queryWrapper` 渲染页面，验证数据展示、提交交互、写后查询失效（含 `serverSessionKey`）以及后端报错时的 `IpcErrorMessage` 展示。

## 6. 登记装配

DeskBase 不做目录自动扫描，新增模块必须把下面这些显式装配点全部补齐（缺任何一处，装配检查或编译都会直接拦下来）：

| 装配点 | 要改什么 |
|---|---|
| [Cargo.toml](../Cargo.toml) | `[workspace.dependencies]` 增加 `deskbase-module-<id> = { path = "crates/module-<id>" }` |
| [src-tauri/Cargo.toml](../src-tauri/Cargo.toml) | `[dependencies]` 增加 `deskbase-module-<id>.workspace = true` |
| [src-tauri/src/modules.rs](../src-tauri/src/modules.rs) | `DECLARATIONS` 数组加 `&deskbase_module_<id>::DECLARATION` 并更新数组长度；`registry(...)` 接收并注册服务 |
| [src-tauri/src/boot.rs](../src-tauri/src/boot.rs) | 复用同一个 `Arc<BackendClient>` 构造服务，加入 `Services`，传给 `modules::registry` 和 `AppState` |
| [src-tauri/src/state.rs](../src-tauri/src/state.rs) | `AppState` 增加字段 `pub <id>: Arc<...Service>` |
| [src-tauri/src/data.rs](../src-tauri/src/data.rs) | 恢复预校验里的 `modules::registry(...)` 调用同步传入新服务 |
| [src-tauri/src/commands/list.rs](../src-tauri/src/commands/list.rs)、[contract.rs](../src-tauri/src/contract.rs) | 登记命令签名并导出所有 IPC 入参/出参类型 |
| [src/app/module-registry.ts](../src/app/module-registry.ts) | 静态导入清单并加入 `manifests` 数组（顺序与 Rust `DECLARATIONS` 一致） |
| [presets/full.toml](../presets/full.toml)、[tool.toml](../presets/tool.toml)、[minimal.toml](../presets/minimal.toml) | 显式声明 `[modules.<id>]`；依赖 `server` 的模块在 `server` 关闭的预设（如 `minimal`、`tool`）里必须设 `enabled = false` |
| [src/core/i18n/zh-CN.json](../src/core/i18n/zh-CN.json)、[en-US.json](../src/core/i18n/en-US.json) | 补齐 `modules.names.<id>`、`nav.<id>` 和页面全部 `t(...)` 文案键 |
| [src/app/module-registry.test.ts](../src/app/module-registry.test.ts) 与预设/导航测试 | 同步模块 ID 清单；预设模块列表还要同步 [crates/desktop/src/config/tests/settings.rs](../crates/desktop/src/config/tests/settings.rs) 和 [scripts/preset.test.mjs](../scripts/preset.test.mjs)；若新模块往顶层 `nav` 加了入口，更新 [src/app/app.test.tsx](../src/app/app.test.tsx) 的主导航断言；若贡献了常驻 `headerWidgets` 发 IPC 查询，顺手在 [src/app/app.test-support.tsx](../src/app/app.test-support.tsx) 补默认 mock；若用到新图标，在 [src/kit/icons.ts](../src/kit/icons.ts) 显式注册 |

改完后先刷新一次 `Cargo.lock`（因为 `pnpm generate` 默认带 `--locked`，新建 crate 还没进锁文件会报错），再生成合同：

```powershell
cargo metadata --format-version 1 --offline > $null
pnpm generate
```

`pnpm generate` 会自动更新 `src/lib/generated/**`（含 `commands.ts`、`permissions.ts`、`assembly.ts` 和所有 TS 类型）与窗口 ACL。不要手改生成文件。

## 7. 跑检查

在仓库根目录依次执行四条命令，全部通过才算接完：

```powershell
pnpm generate
pnpm test
pnpm check
pnpm build
```

- `pnpm generate`：重建 IPC 命令封装、类型定义和装配目录；
- `pnpm test`：跑完 Rust、前端 Vitest 和脚本单测；
- `pnpm check`：一次过 `cargo fmt`、`clippy`、`tsc`、分层与品牌检查、IPC 漂移与双语键检查、Kit 规范、装配一致性（A1–A7）和 Biome；
- `pnpm build`：验证前后端完整生产构建。
