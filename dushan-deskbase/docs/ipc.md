# 命令与 IPC

应用命令只有一份权威清单：[src-tauri/src/commands/list.rs](../src-tauri/src/commands/list.rs)。每项同时声明准入类别、入口、权限、输入、输出和可选事件类型；Tauri 注册、前端函数、权限映射和窗口 ACL 均由它派生。

## 准入与身份是两个维度

| 准入类别 | 合同 | 当前用途 |
|---|---|---|
| normal | 持有共享许可；维护独占或关闭时拒绝进入 | 查询、业务变更、任务提交与监视 |
| maintenance | 先鉴权，排空普通操作并取得独占，再次鉴权后执行 | 完整备份导出、恢复提交、更新安装 |
| control | 不解析身份、不访问数据库；维护期间仍可用，关闭后拒绝 | 窗口控制及长操作取消 |

实现见 [OperationGate](../crates/framework/src/maintenance.rs)与[统一入口](../crates/framework/src/ipc.rs)。维护命令不因等待独占而永久复用旧身份。`app.operation.busy` 表示正在维护，`app.lifecycle.closing` 表示已关闭准入；前端应按操作状态呈现，不把它们当作认证失败。

普通及维护命令从以下三种身份入口中选择：

| 入口 | 身份要求 | 用法 |
|---|---|---|
| execute | 活动身份；逐个核验清单中的全部权限 | 业务读写、本人任务、原生设置 |
| execute_session | 有效会话身份，允许应用锁定状态 | 解锁、退出登录、会话活动、文件选择接入 |
| execute_public | 身份可为空 | 认证状态、登录、初始化、恢复与公共界面设置 |

会话入口不意味着可以绕过用例自己的状态校验，公共入口也不意味着所有字段任意可写。例如 `app_settings_update` 对开发者模式变更另行要求活动身份。控制命令使用独立的 `execute_control`，保护来自窗口 ACL 和参数、窗口或令牌校验。

本机执行身份由 [account](../crates/module-account/src/auth.rs)解析：未开启本机登录保护（`auth.mode = "none"`）时仍解析为本机所有者；用户标识、权限集合和系统身份不接受前端传入。登录 ai-native 服务器的会话和令牌由服务器连接模块与 `deskbase-backend` 在 Rust 侧维护，令牌不进网页。后台工作经可信的执行上下文与权限查询端口运行。统一入口先检查准入与所属模块，再解析身份，禁用模块不能借公共或会话入口执行。

## 权限与窗口 ACL

模块权限来自 [ModuleDeclaration](../crates/framework/src/module/mod.rs)，命令所需权限来自唯一清单。例如 `demo_sample_import` 同时要求写入与导入权限；多个权限是全部满足关系。前端的路由或按钮可见性不能代替后端检查。

Tauri 的 [main capability](../src-tauri/capabilities/main.json)只向 `main` 窗口授予生成的应用命令权限。每个应用命令的允许项由 [build.rs](../src-tauri/build.rs)生成；新增命令需同时进入生成链。备份、恢复、更新和窗口控制还在用例中检查主窗口或所有者。不要给新窗口复制全套 ACL 来绕开这些边界。

文件路径通过原生选择或接入队列转换成一次性令牌，绑定主体、用途和期限。业务命令消费令牌，不接受前端直接指定任意磁盘路径，见[数据](data.md#本机文件)。

## 流、任务与取消

[StreamEvent](../crates/framework/src/stream.rs)使用以下协议：先发送 `started` 交付流 ID，随后发送带递增序号的 `delta` 或进度，最后以 `succeeded`、`failed`、`cancelled`、`unknown` 之一结束。终态至多一次；传输失败会注销流并触发取消。

流属于执行主体与窗口 scope。`app_stream_cancel` 只能取消同一主体和 scope 的流，未知流 ID 幂等；窗口刷新或销毁、应用退出会取消相应流。前端使用 [subscribeStream](../src/lib/ipc/stream.ts)管理回调，卸载时调用其 `dispose`；即使 `started` 尚未到达，也会在取得 ID 后请求取消。

必须区分三种取消：

- `app_stream_cancel` 取消传输订阅；停止任务监视不等于取消数据库里的任务。
- `app_job_mine_cancel` 取消本人持久任务；开发工具有自己的授权取消命令。任务提交只返回任务 ID，随后读取快照或监视变化，见[任务](data.md#任务与计划)。`devtools_job_get` 返回的 `JobDetail` 包含 `canRetry` 与 `retryDisabledReason`（可取 `moduleDisabled`、`oneShotInputExpired`、`invalidInput` 或 `null`）；`devtools_job_retry` 在重置状态前会经处理器校验前置条件（如所属模块停用时返回 `app.module.disabled`，一次性文件句柄耗尽或失效时返回 `app.exchange.file_token_invalid` 并保留原失败诊断）。导入在发起 COMMIT 前可取消并回滚。进入提交窗口后，取消请求不能判定结果。数据库明确拒绝提交或写入已回滚时按原失败或取消路径处理。提交回执丢失或等待回执时被强制关闭，任务进入 `needs_review`，订阅以 `unknown`（`jobs.needsReview`）结束，须核对业务数据，不自动重试。导出文件落盘或导入提交已确认后，迟到取消不会覆盖成功结果。
- `app_operation_cancel` 是 control 命令，用操作 ID 取消备份预检、导出或更新下载等可取消操作，维护期间可用。提交边界之后不能靠取消撤销恢复或安装。

`app_stream_cancel` 本身属于 normal，维护期间可能被拒绝；不能用它替代操作取消入口。窗口状态订阅 `app_window_watch` 则直接传输 `WindowEvent`，不使用通用流封套；其释放由窗口生命周期处理。具体适配见 [stream.rs](../src-tauri/src/stream.rs)及[窗口事件客户端](../src/core/window-events.ts)。

## 错误与翻译

IPC 错误只含 `code`、字符串参数表 `params`、`traceId`，定义见 [IpcError](../src/lib/generated/IpcError.ts)。错误码统一三段；内核和宿主使用 `app` 前缀，远端后端客户端 [deskbase-backend](../crates/backend/src/error.rs) 使用 `backend` 前缀（由 [ipc_contract.rs](../src-tauri/examples/ipc_contract.rs) 汇总 `deskbase_backend::ERROR_CODES` 写入 [error-codes.ts](../src/lib/generated/error-codes.ts)），业务模块用自己的模块前缀。内部错误清空公开参数，原因链仅留在后端日志。

前端的[调用封装](../src/lib/ipc/invoke.ts)只转发公开字段；无法识别的失败转换为 `app.ipc.unexpected`，不把原始异常内容显示给用户。[IpcErrorMessage](../src/core/ipc-error.tsx)通过错误码翻译并显示追踪 ID。后端及任务消息使用稳定消息键和参数，由[宿主翻译适配](../src-tauri/src/i18n.rs)处理；错误码、字典值或消息键都不能用本地化文本替代。

## ai-native 后端接入与错误码

远端请求统一走 [deskbase-backend](../crates/backend/src/client.rs)，不把访问令牌或刷新令牌暴露给网页前端：

- **统一返回与判错**：`dushan-ai-native` 在 HTTP 200 下返回含必填 `{ code, data, message }` 字段的 JSON 信封（缺失 `data` 或 `message` 键直接报 `backend.protocol.invalid`），`BackendClient` 以 `code != 0` 判错并映射为下表 26 个 `backend.*.*` 错误码；错误参数仅写入受控的 `params.serverCode`（`1004008` 另附本地静态 `params.origin`），不向 IPC、界面或持久日志透传上游自由文本。
- **令牌续期、会话快照与来源放行**：访问令牌仅存内存，刷新令牌按 `Path=/app-api/member/auth` 从 `Set-Cookie` 动态提取并存进系统凭据库（直登响应缺少有效刷新 Cookie 直接返回 `backend.protocol.invalid`）。登录（`login`）与会话恢复（`restore_session_for_subject`）后都会调用 `GET /app-api/member/user/get` 核对主体 `id` 与认证应答 `userId` 一致（热续期亦先核对原会话主体再落盘轮换 Cookie），并在 Rust 侧按必传 `&ServerUrl` 安全拉取校验头像编码为 `avatarDataUrl`，随后才发布内存只读会话快照 `BackendSessionSnapshot`（含单调本地 `sessionId`，不含令牌原文）；已登录请求（`request_json` / `request_multipart_json` 及按会话绑定的 `*_for_session` 变体）发往 `{server_url}/app-api{path}`，遇 HTTP 401 或令牌失效业务码时在 Rust 侧经单飞锁调 `POST /app-api/member/auth/refresh-token` 续期并重试一次。若远端写操作改动了当前会员基础资料（如 `profile_update`、`profile_avatar_upload`），Rust 侧须绑定发起会话 `session_id` 发起单次 `GET /app-api/member/user/get`（先校验主体与协议字段再决定是否下载头像，随后经 `BackendClient::replace_session_user_for_session` 原子更新当前会话快照，期间退出、换人或同人重登均返回 `backend.auth.session_expired` 且不覆盖新会话快照），并返回 `ProfileWriteResult`（`Synced { profile }` 或经统一 IPC 错误日志通道投影的 `RefreshFailed { error }`）以区分写入成功与写后刷新失败；前端在 `Synced` 时直接写回资料缓存并按世代失效 `serverSessionKey` 以刷新顶栏与设置页显示，在 `RefreshFailed` 时提示已提交并提供仅重拉取的“重试刷新”。续期与登出请求均发送当前平台的 `Origin`（[origin.rs](../crates/backend/src/origin.rs)）：Windows（及 Linux）为 `http://tauri.localhost`，macOS 与 iOS 为 `tauri://localhost`。部署管理员必须在 ai-native 的 `system.allowed_origins` 中放行对应来源，否则续期返回 `1004008`（`backend.auth.origin_denied`），客户端按会话过期处理并在登录页提示配置，详见[连接 ai-native 服务器](server.md)。

| 错误码 | 对应触发条件 / ai-native 业务码 |
|---|---|
| `backend.url.invalid` | 非本机回环地址未使用 `https://`（仅 `localhost`、`127.0.0.0/8`、`[::1]` 允许 `http://`），或含凭据、查询参数、片段等非法字符、规范化超 512 字符 |
| `backend.network.unreachable` | 无法与远端服务器建立网络连接 |
| `backend.network.timeout` | 连接或等待远端服务器响应超时 |
| `backend.protocol.invalid` | 响应体超过 4 MiB 上限（含 2xx、非 2xx 与分块流）、响应不是含 `{ code, data, message }` 的约定信封 JSON、反序列化失败、直登缺少有效刷新 Cookie、响应主体与会话不符、写接口返回否定布尔结果、非法会员性别枚举/空会员编号或非法站内信时间戳，或未分类非 2xx |
| `backend.auth.invalid_credentials` | 手机号或密码错误（`1003003000`） |
| `backend.auth.user_disabled` | 会员账号已停用（`1003003001`、`1004005`） |
| `backend.auth.account_locked` | 登录失败过多被锁定（`1003003003`） |
| `backend.auth.captcha_required` | 密码登录或匿名发短信需要滑块凭证（`1003003002`） |
| `backend.auth.captcha_incorrect` | 拼图位置错误，可重新拖动（`1002002`） |
| `backend.auth.captcha_expired` | 挑战过期、次数耗尽或凭证失效（`1002003`–`1002005`） |
| `backend.auth.password_invalid` | 新密码不符合策略（`1002003013`–`1002003015`、`1002003017`、`1002003018`） |
| `backend.auth.sms_code_invalid` | 短信验证码不存在、错误、已使用或尝试次数过多（`1002014000`、`1002014002`、`1002014003`、`1002014006`、`1003003007`） |
| `backend.auth.sms_code_expired` | 短信验证码已过期（`1002014001`） |
| `backend.auth.sms_scene_not_allowed` | 当前认证入口不支持请求的短信场景（`1003003006`） |
| `backend.auth.origin_denied` | 服务端拒绝桌面端 `Origin`（`1004008`，附 `params.origin`） |
| `backend.auth.session_expired` | 未登录、令牌失效或续期失败（HTTP 401，`401`、`1004001`–`1004004`、`1004006`、`1002000006`、`1002000009`、`1002000010`） |
| `backend.auth.permission_denied` | 缺少后端接口访问权限或无权操作他人设备（HTTP 403，`403`、`1004007`、`1002003012`） |
| `backend.member.user_not_found` | 会员用户不存在（`1003001000`） |
| `backend.member.mobile_not_bound` | 当前会员尚未绑定手机号，或手机号未注册会员（`1003001001`） |
| `backend.member.mobile_used` | 手机号已被其他会员绑定使用（`1003001002`、`1003003005`） |
| `backend.file.empty` | 上传的文件为空（`1001003002`，或本机预校验为空文件） |
| `backend.file.type_not_allowed` | 上传的文件类型不在允许范围内（`1001003003`，或本机魔数校验未通过） |
| `backend.file.size_exceeded` | 上传的文件大小超过允许上限（`1001003004`，或本机预校验超过 2 MiB） |
| `backend.server.rate_limited` | 触发限流或短信发送频率限制（HTTP 429，`429`、`1002014004`、`1002014005`、`1008021`） |
| `backend.server.not_found` | 接口、公告或站内信资源不存在（HTTP 404，`404`、`1002008010`、`1002008020`） |
| `backend.server.error` | 其他服务端业务错误或 5xx 响应 |

### 远端业务命令

登录、短信、密码重置和滑块命令都使用启动时确定的 `server.url`，入参不含地址。会员密码策略由个人中心通过 `profile_password_policy` 查询。地址无效、启用 `server` 时缺少地址或模块开关配错，都会在启动的配置阶段报 `app.config.invalid`。参数只有 `path`，弹窗会指出出错的项，例如 `server.url` 或 `modules.trade.enabled`。恢复预检遇到同类错误会返回 `app.backup.invalid_archive`，不生成恢复计划。

下表列出[命令清单](../src-tauri/src/commands/list.rs)中的远端业务命令示例。宿主先检查本机活动身份和模块开关。

| 模块 | 命令与签名（入参 => 出参 DTO） | 用途 |
|---|---|---|
| server | `server_session_status() => ServerSessionStatus` | `rememberedMobile` 只返回上次的手机号或 `null`。只有记录地址与配置一致、会员主体和凭据都匹配时才自动登录。换地址后只在本机删旧凭据并关闭自动登录，不请求旧地址。登录后 `ServerSession.serverUrl` 用于只读显示和隔离业务缓存 |
| server | `server_login(ServerLoginInput) => ServerSession` | 以会员手机号和密码登录（`POST /app-api/member/auth/login`），校验刷新 Cookie 与会员资料主体一致后持久化凭据并发布含 `sessionId` 的内存会话，`deletionCancelled` 标明本次登录是否撤销了注销申请 |
| server | `server_captcha_get(ServerCaptchaGetInput) => ServerCaptcha` | 按用途获取滑块拼图（`POST /admin-api/system/captcha/get`） |
| server | `server_captcha_check(ServerCaptchaCheckInput) => String` | 提交挑战标识、用途和原图横坐标，返回一次性凭证（`POST /admin-api/system/captcha/check`） |
| server | `server_sms_send(ServerSmsSendInput) => u32` | 发送登录或重置密码短信，返回验证码位数（`POST /app-api/member/auth/send-sms-code`） |
| server | `server_sms_login(ServerSmsLoginInput) => ServerSession` | 短信登录并复用密码登录的凭据校验和会话提交（`POST /app-api/member/auth/sms-login`），同样返回 `deletionCancelled` |
| server | `server_password_reset(ServerPasswordResetInput) => ()` | 通过短信验证码重置密码，不建立会话（`PUT /app-api/member/user/reset-password`） |
| server | `server_logout(ServerLogoutInput) => ServerLogoutResult` | 按可选 `sessionId` 核对会话代次。省略时固定登记那一刻的代次，即使当时没有活动会话也不能断开排队期间建立的新连接。过代返回 `backend.auth.session_expired`，不撤销或改写新连接。收到有效退出意图后立即将目标会话标为退出中，阻断后续普通请求、在途读取和续期结果发布（在途续期取得的新凭据仅用于撤销）。无内存会话时仅在保存的服务地址、主体与刷新凭据归属全部核验通过后才走 Cookie 单凭据撤销（`POST /app-api/member/auth/logout`），无法核验则仅清本机；活动会话遇双凭据族冲突 `1004002` 时退回仅带当前访问令牌撤销。本机清理完成时返回 `remoteConfirmed` 或 `remoteUnconfirmed`（网络失败或无法核验），本机凭据或持久化清理失败时仍返回对应的 `server.logout.*` 错误码 |
| profile | `profile_get() => UserProfile` | 拉取当前会员资料（`GET /app-api/member/user/get`），先核对主体一致与协议字段合法性（非空 `id`、`sex` 为 `null` 或 `0..=2`），再按绑定会话来源编码 `avatarDataUrl` 并同步当前会话快照 |
| profile | `profile_update(ProfileUpdateInput) => ProfileWriteResult` | 绑定 `sessionId` 按白名单增量字段更新昵称、头像地址（空串表示清空）与性别（`PUT /app-api/member/user/update`，全空字段直接返回 `app.input.invalid`），校验返回 `true` 后单次 `GET /app-api/member/user/get` 同步快照，返回 `Synced { profile }` 或带日志投影错误的 `RefreshFailed { error }` |
| profile | `profile_avatar_upload(ProfileAvatarUploadInput) => ProfileWriteResult` | 先核验 `sessionId` 再消费 `FilePurpose::Store` 一次性文件令牌，本机限长读入（≤ 2 MiB）并校验图片魔数后全程绑定 `sessionId` 上传（`POST /app-api/infra/file/avatar-upload`）、写入资料（`PUT /app-api/member/user/update`）并单次 `GET /app-api/member/user/get` 刷新快照，返回 `Synced { profile }` 或 `RefreshFailed { error }` |
| profile | `profile_password_policy() => Option<PasswordPolicy>` | 按当前已连接服务器查询会员密码策略 |
| profile | `profile_password_sms_send(ProfilePasswordSmsSendInput) => u32` | 绑定 `sessionId` 向当前已登录会员绑定手机发送改密短信验证码（`POST /app-api/member/auth/send-member-sms-code`，场景 `3`），会话不匹配返回 `backend.auth.session_expired` 且零外呼，成功返回验证码位数 |
| profile | `profile_password_update(ProfilePasswordUpdateInput) => ()` | 绑定 `sessionId` 校验短信验证码并修改当前会员登录密码（`PUT /app-api/member/user/update-password`），校验返回 `true` |
| profile | `profile_deletion_sms_send(ProfileDeletionSmsSendInput) => u32` | 绑定 `sessionId` 向当前会员绑定手机发送注销验证码（`POST /app-api/member/auth/send-member-sms-code`，场景 `5`），返回验证码位数 |
| profile | `profile_deletion_request(ProfileDeletionRequestInput) => ()` | 绑定 `sessionId` 提交验证码申请注销（`POST /app-api/member/user/request-deletion`），成功后所有会话失效，7 天内可用密码或短信登录撤销 |
| profile | `profile_levels() => Vec<ProfileLevelThreshold>` | 读取按等级序号升序排列的启用等级与经验门槛（`GET /app-api/member/level/list`），仅在有下一级门槛时显示经验差额 |
| profile | `profile_point_page(ProfilePointPageInput) => ProfilePointPage` | 按 `page` 和 `pageSize` 查询本人积分流水（`GET /app-api/member/point/record/page`），`isDefaultTitle` 为真时按 `bizType` 翻译系统原因，自定义或无对应译文的标题原样显示 `title` |
| profile | `profile_sign_in_summary() => ProfileSignInSummary` | 读取连续签到天数及今日状态（`GET /app-api/member/sign-in/record/get-summary`） |
| profile | `profile_sign_in(ProfileSessionInput) => ProfileSignInReward` | 绑定 `sessionId` 签到（`POST /app-api/member/sign-in/record/create`），返回本次积分、经验及连续天数。成功后刷新资料、统计和流水 |
| profile | `profile_online_devices() => Vec<OnlineDevice>` | 查询当前会员在线设备列表（`GET /app-api/member/user/online-devices`） |
| profile | `profile_kickout_other_devices(ProfileSessionInput) => ()` | 绑定 `sessionId` 退出其他所有设备（`DELETE /app-api/member/user/online-devices/others`）。后端仅保留当前会话族，包括与本机同类的其他登录也会退出 |
| profile | `profile_kickout_device(KickoutDeviceInput) => ()` | 绑定 `sessionId` 强制下线当前会员的其他在线设备（`DELETE /app-api/member/user/online-devices/{tokenId}`，本机先校验非当前设备并校验返回 `true`） |
| inbox | `inbox_list(InboxListInput) => InboxPage` | 分页查询当前会员站内信列表（`GET /app-api/system/notification/message/my-page`），支持已读状态与标题筛选，校验消息时间戳格式（非法返回 `backend.protocol.invalid`） |
| inbox | `inbox_get(InboxIdInput) => InboxMessage` | 按 ID 获取单条站内信详情（`GET /app-api/system/notification/message/get`），校验时间戳格式，不存在或非本人返回 `backend.server.not_found` |
| inbox | `inbox_unread_count() => u32` | 查询当前会员未读站内信数量（`GET /app-api/system/notification/message/get-unread-count`） |
| inbox | `inbox_mark_read(InboxReadInput) => ()` | 绑定 `sessionId` 批量标记站内信已读（`PUT /app-api/system/notification/message/update-read`，单次 1–100 条），会话不匹配返回 `backend.auth.session_expired` 且零外呼，校验返回 `true`（`false` 返回 `backend.protocol.invalid`） |
| inbox | `inbox_mark_all_read(InboxMarkAllReadInput) => ()` | 绑定 `sessionId` 将当前会员全部站内信标记为已读（`PUT /app-api/system/notification/message/update-all-read`），会话不匹配返回 `backend.auth.session_expired` 且零外呼，校验返回 `true`（`false` 返回 `backend.protocol.invalid`） |
| inbox | `inbox_notify_new(InboxNotifyInput) => bool` | 经宿主端口按统一桌面通知门控（总开关、通知模块启用状态、免打扰时段与前台静默策略）投递未读净增系统通知（不含消息正文，不发远端 HTTP 请求）；策略跳过或 `notify` 停用返回 `false`，真实投递失败原样返回错误 |
| announcement | `announcement_page(AnnouncementPageInput) => AnnouncementPageResult` | 分页查询会员可见通知公告（`GET /app-api/system/announcement/page`），支持标题检索 |
| announcement | `announcement_get(AnnouncementGetInput) => AnnouncementItem` | 按 ID 获取单条通知公告详情（`GET /app-api/system/announcement/get`），不存在或不可见返回 `backend.server.not_found` |
| customerservice | `customerservice_watch(ChatWatchInput; ChatHint) => ()` | 订阅客服连接状态和消息刷新提示（`ChatHint` 流），消息正文通过历史记录查询 |
| customerservice | `customerservice_current(ChatScope) => Option<ChatCurrent>` | 查询当前会员的客服会话（`GET /app-api/im/service/current`），无会话时返回 `null` |
| customerservice | `customerservice_history(ChatHistoryInput) => ChatHistory` | 按会话和消息序号分页查询聊天记录（`GET /app-api/im/service/message/list`） |
| customerservice | `customerservice_send(ChatSendInput) => ChatReceipt` | 发起咨询并发送首条消息（`POST /app-api/im/service/enter`），或向已有会话发送消息（`POST /app-api/im/service/message/send`） |
| customerservice | `customerservice_result(ChatResultInput) => Option<ChatReceipt>` | 按 `requestId` 查询发送回执（`GET /app-api/im/service/message/send-result`），首条消息先查询会话操作结果（`GET /app-api/im/service/action-result`） |
| pay | `pay_order_page(PayPageInput) => PayPageResult` | 分页查询当前会员的待付订单（`GET /app-api/pay/order/page`） |
| pay | `pay_order_get(PayGetInput) => PayOrder` | 按订单 ID 查询订单详情（`GET /app-api/pay/order/get`） |
| pay | `pay_order_submit(PaySubmitInput) => PaySubmitResult` | 按订单 ID、版本号和支付产品提交支付（`POST /app-api/pay/order/submit`） |
| pay | `pay_order_sync(PayVersionInput) => PayOrder` | 按订单 ID 和版本号同步支付状态（`POST /app-api/pay/order/sync`） |
| pay | `pay_order_close(PayVersionInput) => PayOrder` | 按订单 ID 和版本号关闭订单（`POST /app-api/pay/order/close`） |

退出开始时前端取消会员资料、收件箱、公告和会话查询。首次读取和续期后重放均在返回前核对发起会话仍然活动。已确认写入的 JSON 或 multipart 请求保留提交事实，不重发，不更新旧界面。改密后只有 `remoteConfirmed` 表示服务端已确认注销。过代时不提示清理或注销结果，不刷新新会话。

`server_logout` 在内存会话清理之后若本机清理未完全成功，会按实际失败面返回以下三个模块错误码（均已随生成合同导出至 [error-codes.ts](../src/lib/generated/error-codes.ts)）：

- `server.logout.secret_cleanup_failed`：内存会话已清且本地 `auto_connect` 已关闭，但删除系统凭据库中的刷新令牌失败。
- `server.logout.persistence_failed`：内存会话与活动会话刷新令牌已清，但读取本地连接记录或写库关闭 `auto_connect` 失败。
- `server.logout.cleanup_incomplete`：刷新令牌清理（含无活动会话且读取连接记录失败以致无法定位记住凭据的情形）与本地连接持久化清理均未完成。

## 使用与扩展

前端调用 [commands.ts](../src/lib/generated/commands.ts)导出的类型化函数，例如 `appSettingsGet`；不要手写另一份命令名称、输入或返回类型表。要对接新的 ai-native 后端业务模块并新增命令，可直接按[接入一个 ai-native 后端模块](backend-module.md)的步骤操作。

新增命令时：

1. 在所属模块实现用例，在宿主写薄适配；明确选择身份入口和准入类别。
2. 在唯一清单中登记输入、输出、权限与事件；新权限和错误码同时加入模块声明，补齐翻译。
3. 运行生成命令，使用生成函数接入前端；验证禁用模块、身份、权限、窗口边界及相应取消行为。

## 生成合同

```powershell
pnpm.cmd generate
```

[scripts/generate.mjs](../scripts/generate.mjs)驱动 [ipc_contract.rs](../src-tauri/examples/ipc_contract.rs)，将 Rust DTO、命令函数与各种键目录写入 [src/lib/generated](../src/lib/generated)，并刷新主窗口 capability。类别表位于 [admission-commands.ts](../src/lib/generated/admission-commands.ts)，模块与预设目录位于 [assembly.ts](../src/lib/generated/assembly.ts)。发行配置的公开投影也由生成流程维护。

运行 `pnpm check` 时，[check-ipc.mjs](../scripts/check-ipc.mjs)检查命令及生成合同。派生项目修改声明后应重新生成，不能仅编辑 TypeScript 或 ACL 让检查表面一致。
