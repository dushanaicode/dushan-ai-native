# 配置文件与设置

配置分为设备和应用启动配置、声明式业务参数、秘密三类。启动配置由 desktop 建模，业务参数由模块声明，秘密由专用存储读取；设置页消费这些合同，不持有任意键写文件的能力。

## 状态目录

桌面程序依次使用 `--state-root`、`DESKBASE_STATE_ROOT`、平台应用数据目录选择状态根。显式空路径、父级跳转和目录链接会被拒绝。数据库工具要求显式状态根，不能回退到用户数据目录。路径选择见 [state_root.rs](../crates/desktop/src/state_root.rs)，桌面参数见 [boot.rs](../src-tauri/src/boot.rs)。

状态根承载 `config.toml`、数据库、本机文件、日志和原生状态，详见[数据](data.md)。开发命令固定使用 `Temp/dev-state`。自动化运行应明确指定独立状态目录，并按仓库规则加载 `scripts/environment.mjs`，将临时与缓存目录放在 `Temp/`；不改写用户 home。

## 配置来源与锁定

加载顺序是代码默认值 → [产品配置](../config.toml) → 状态目录的 `config.toml` → `DESKBASE__` 环境变量 → `--set`。后面的值优先。产品配置编译进程序，状态目录只要写这台电脑要改的项。两份文件中同名的表逐层合并，其他值直接替换。

环境变量用双下划线分隔段名和键名，例如 `DESKBASE__SERVER__URL`。命令行用点分隔，可以多次传入 `--set`，例如 `--set ui.theme=dark` 和 `--set modules.demo.enabled=false`。

[加载器](../crates/desktop/src/config/loader/mod.rs)拒绝未知字段和非法值。状态目录缺少配置文件时继续用产品配置，读取时不会创建文件。地址或模块开关配错时，启动弹窗会显示 `app.config.invalid` 和出错的项，不显示值。例如只关闭支付却保留交易时，弹窗指出 `modules.trade.enabled`。终端的标准错误会说明原因，语法错误会标出是哪份文件。

代码默认值和产品配置的来源都记为 `default`。只有状态目录里写的项才记为 `file`。环境和命令行分别记为 `environment` 和 `commandLine`。它们覆盖的设置是只读的，保存或重置会返回 `app.settings.overridden`。详见 [source.rs](../crates/desktop/src/config/source.rs)。

设置通过具体更新 DTO 提交，校验本次变更并在同目录原子替换成功后更新内存；保留未改字段及相关注释，见 [persist.rs](../crates/desktop/src/config/persist.rs)。手工编辑启动配置后重启，不能把文件修改当作已更新运行内存。

## 配置项入口

以下表给出基础版配置的主要边界；完整字段由链接中的类型定义，连接细节见[数据](data.md)和[原生能力](native.md)。

| 配置段或键 | 合同与实现 |
|---|---|
| `auth.mode` | `none` 或 `login`；可选的本机所有者保护与应用锁（不含 ai-native 服务器登录）。本机策略包括会话时长、验证码及失败锁定阈值，见 [module.rs](../crates/desktop/src/config/module.rs) |
| `server.url` | 后端服务根地址，例如 `https://api.example.com`。只允许本机回环用 HTTP。启用 `server` 时必填。缺失或无效时，启动弹窗会指出 `server.url`。设置页和 IPC 都不能改地址 |
| `modules` | 各模块的 `enabled` 开关。启动时检查依赖，见[模块](modules.md) |
| `ui.language` | `zh-CN` 或 `en-US` |
| `ui.theme` | 颜色模式：`light`、`dark`、`system`，见 [appearance.rs](../crates/desktop/src/config/appearance.rs) |
| `ui.theme_style` | 视觉主题：当前为 `standard`，见[主题与外观](#主题与外观) |
| `ui.accent`、`ui.density`、`ui.motion` | 强调色、密度（`comfortable` 或 `compact`）、动效（`system`、`on` 或 `off`） |
| `ui.developer_mode` | 开发入口及演示业务的可用条件；变更要求活动身份 |
| `logging.level`、`logging.retention_days` | 日志等级与保留策略，见 [logging](../crates/framework/src/logging/mod.rs) |
| `notify.desktop` | 桌面通知总开关；通知偏好另属模块参数 |
| `window.restore_state`、`window.titlebar`、`window.close_action` | 窗口状态恢复、系统标题栏、关闭行为，见 [native.rs](../crates/desktop/src/config/native.rs) |
| `tray.enabled`、`autostart.enabled`、`shortcuts.show_main` | 托盘、自启意图、显示主窗口的全局快捷键；系统实际状态另行返回 |
| `network.proxy_mode`、`network.proxy_endpoint`、`network.proxy_auth` | HTTP 代理只用于应用更新，凭据不写入配置文件 |
| `updater.check_on_start` | 启动后检查更新（默认关闭）；`release.json` 为 `null` 时不可启用 |
| `database` | SQLite 或远端 MySQL/PostgreSQL；远端密码只配置秘密键，见 [database loader](../crates/desktop/src/config/loader/database.rs) |
| `cache` | 本地缓存或 Redis，见 [cache loader](../crates/desktop/src/config/loader/cache.rs) |
| `jobs.max_concurrency`、`jobs.lease_seconds` | 任务执行器并发与租期，见 [JobsConfig](../crates/framework/src/job/config.rs) |

开发时可用 `pnpm preset` 给新状态目录创建配置，见[预设](modules.md#预设与运行时禁用)。外观部分的默认值为：

```toml
[ui]
language = "zh-CN"
theme = "system"
theme_style = "standard"
accent = "neutral"
density = "comfortable"
motion = "system"
developer_mode = false
```

## 声明式参数与秘密

[ParamDeclaration](../crates/framework/src/param/mod.rs)声明键、分组、排序、类型、默认值、读写权限与生效时机。支持文本、整数、布尔、枚举选择和秘密；类型边界在注册和写入时校验。参数来源仅有默认值与数据库，不沿用启动配置覆盖链。

普通值由 [ParamStore](../crates/framework/src/param/store.rs)持久化，返回行版本供并发更新检查。生效时机由使用方遵守：`NextRead` 表示下一次读取，`NextJob` 表示任务开始时读取一次。当前 `demo.batch_size` 在[测算处理器](../crates/module-demo/src/jobs.rs)开始执行时读取，排队中的任务可能读到新值，已经运行的任务不随设置变化调整批次。`account.idle_lock_minutes` 控制空闲锁定，通知参数见 [notify 声明](../crates/module-notify/src/lib.rs)。

`app_setting_list` 按模块启用和读权限过滤；查看禁用模块参数还要求开发者模式。`app_setting_set`、`app_setting_reset` 检查写权限和版本，不能借知道键名越权。[ParamForm](../src/core/settings/param-form.tsx)根据声明生成控件，并使用[设置草稿](../src/core/settings/drafts.tsx)保存未提交编辑。

秘密参数的值与默认值在列表中始终为空，只返回是否设置等元数据；值进入系统凭据库，数据库只保留状态。通用 [SecretStore](../crates/framework/src/secret/mod.rs)先读取由秘密键派生的 `DESKBASE_SECRET__` 环境变量，再读凭据库；存在的空值或读取错误不会回退。命名空间绑定规范化状态根，移动状态目录后不会自动获得原凭据。

数据库与 Redis 的密码键、代理凭据也经此秘密存储读取。远端 ai-native 服务器的刷新令牌同样存入 `SecretStore`：由 `deskbase-backend` 按 `backend.refresh.<SHA-256(server_url + "\0" + mobile)>` 派生键名（[cookie.rs](../crates/backend/src/cookie.rs)）。直接登录时，服务端必须返回有效的刷新 Cookie。续期成功时，客户端收到新的有效刷新 Cookie 才替换原值，未收到则沿用原值。访问令牌只留在 Rust 进程内存中，不落盘也不进凭据库。秘密环境覆盖与普通配置来源是两套机制；不要把密码或令牌写进 `config.toml`、导出或日志。代理设置只返回凭据来源和是否设置，更新使用保留、清除或替换动作，见[代理](native.md#http-代理)。

## 设置页分节装配

分节合同位于 [settings.ts](../src/core/contracts/settings.ts)：稳定 ID、路径、翻译键、顺序、模块归属与可见性，以及组件或参数分组两种内容。当前[分节构建器](../src/app/settings/sections.ts)合并[内置分节](../src/app/settings/builtin-sections.ts)、模块清单的设置贡献与未被认领的参数组。

模块可用 `paramGroups` 认领本模块的参数组并提供专用界面；未知组、跨模块认领和重复认领均报错。未认领组自动使用参数表单。分节按顺序和 ID 排序，禁用模块或关闭开发者模式得到不可见结果，缺少本机权限或未满足所属模块的 `requiresServerAuth` 服务器登录要求得到禁止结果；直接访问路径也应用同一判定。

`server` 提供[会员账号](../src/modules/server/server-settings.tsx)分节，路径是 `/settings/server`，顺序为 15，位于“通用”和“外观”之间。这里显示只读服务器地址、会员昵称、手机号和登录时间。开发者模式还会显示最近一次续期的时间和次数。确认退出登录后，客户端清理本机凭据，关闭自动登录，通知后端退出，再回到登录页。手机号会保留。清理失败或后端没有确认时会提示。

`pnpm generate` 从 `src-tauri/release.json` 读取是否配置了更新渠道。未配置时，“通用”隐藏启动检查，“关于”隐藏更新区，“网络与服务”也不显示。直接访问 `/settings/network` 会看到 404。取消渠道前先关掉启动检查。如果状态目录的 `config.toml` 中还留着 `updater.check_on_start = true`，启动会报 `app.update.unconfigured`。把它改成 `false` 再启动。

只有已启用的模块提供开发页面，或开发者模式已经打开时，“高级”才显示开发者模式开关。数据库、缓存、状态目录和配置文件等详情只在开发者模式下显示。

扩展设置时优先在模块声明参数；需要专用交互再在模块清单贡献分节。跨分节草稿与保存提示复用 core 设施，不把业务参数写成新的设备配置项。前端组合根说明见[前端](frontend.md#app-组合根)。

## 主题与外观

外观有五项设置，都在“设置 → 外观”里立即保存并生效，不进草稿：

- **主题**（`ui.theme_style`）：当前内置标准主题。
- **颜色模式**（`ui.theme`）：浅色、深色、跟随系统；提供浅色和深色两套颜色。
- **强调色**（`ui.accent`）：中性（默认）、天蓝、紫罗兰、翠绿、琥珀、玫瑰，调整界面主色。
- **密度**（`ui.density`）：宽松或紧凑；紧凑只收紧控件高度、行高与间距。
- **动效**（`ui.motion`）：跟随系统（默认）、开启、关闭。跟随系统时，系统要求减少动态效果（Windows 关闭“显示动画”）就静止；开启时不受系统设置影响，界面过渡照常播放；关闭后界面完全静止。

宿主在页面加载前注入设置快照；宿主注入脚本与首屏脚本 [appearance.js](../public/appearance.js) 把五项写到 `<html>`：`.dark` 类与 `data-theme-style`、`data-accent`、`data-density`、`data-motion`。前端经 [appearance-bridge.ts](../src/core/appearance-bridge.ts) 读取和更新，其他前端代码不直接访问 `__DESKBASE_*__` 全局。原生标题栏与窗口底色按主题和明暗同步（[chrome.rs](../crates/desktop/src/native/chrome.rs) 的底色表与主题 CSS 的 `--background` 一致，窗口显示前不闪色），见 [window.rs](../src-tauri/src/window.rs)与宿主的 [chrome.rs](../src-tauri/src/native/chrome.rs)。

主题的实现在视觉子系统 `src/visual/`，合同与新增主题的步骤见[前端](frontend.md#视觉子系统与主题)。强制色彩模式下只用系统颜色。样式入口见 [styles.css](../src/app/styles.css)。
