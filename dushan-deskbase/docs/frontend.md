# 前端合同与扩展

前端按文件路径确定层级，静态导入、类型导入、重导出和动态导入均受依赖方向检查。动态导入必须使用字符串字面量。规则正文见[架构](architecture.md)，检查入口为 [check-structure.mjs](../scripts/check-structure.mjs)。

## 分层边界

| 层 | 职责 | 可导入的项目层 |
|---|---|---|
| lib | 纯工具、IPC 传输、生成合同 | 无 |
| kit | 组件、页面模板、令牌、响应式原语 | lib |
| core | 共享状态、合同与业务无关的设施 | lib、kit |
| visual | 主题与外观设置，可整体裁剪 | lib、kit、core |
| shell | Console 布局、导航、命令、窗口及工作台 | lib、kit、core |
| modules | 单个业务模块的页面、查询及清单 | lib、kit、core、本模块 |
| app | 入口及组合根 | 全部 |

模块之间不互相导入。跨层类型放在 [core/contracts](../src/core/contracts)，模块注册表只由组合根读取，经 props 或 context 下发。下层不能为了拿某个类型反向导入 app。`src/main.tsx` 归 app；测试遵守同样分层，辅助代码放在可提供它的最低层。

## kit 组件与模板

[src/kit/index.ts](../src/kit/index.ts)是公共导出目录，图标使用 [icons.ts](../src/kit/icons.ts)中的语义 ID（含 `inbox`、`announcement`、`profile` 等，按需显式导入登记，不接受任意图标库名称）。现有组件覆盖表单、选择器、弹层、反馈、导航、表格、虚拟列表、文本流与窗口控件等；组件 API、受控状态和组合方式以对应源码类型为准，不能在模块内复制一套同用途基础组件。

页面模板放在 [templates](../src/kit/templates)，包括列表、详情、表单容器、主从、仪表盘、向导、状态和对话页面。模板提供布局与插槽，数据加载、命令调用和业务决策留给调用方。普通模块页优先复用模板和 kit，再通过 core 接入状态。

复合交互复用已有 Radix、表格、虚拟化和可调整面板适配。滚动区域使用 [ScrollArea](../src/kit/ui/scroll-area.tsx)，页面标题经 [PageHeader](../src/kit/ui/page-header.tsx)与[标题焦点注册](../src/kit/page-title-focus.tsx)协作；shell、app、modules 不通过 DOM 查询驱动焦点或状态。

kit 的令牌就是标准主题的浅色与深色；紧凑密度（`data-density`）与动效设置（`data-motion`：`system`、`on`、`off`）也在 kit 样式里处理。动效跟随系统时，基础动效遵循系统减动设置；强制色彩使用系统颜色。业务组件消费语义令牌，不自行持有明暗或主题状态；详见[外观合同](settings.md#主题与外观)。

## core 共享设施

| 设施 | 合同与入口 |
|---|---|
| 认证与查询 | [auth.ts](../src/core/auth.ts)读取本机认证状态；[server-session.ts](../src/core/server-session.ts)管理远端服务器会话查询（`serverSessionKey`）与退出，资料更新后需与模块查询一并失效以同步 Rust 侧 `refresh_member_user` 刷新后的快照；[query-client.ts](../src/core/query-client.ts)遇认证或权限错误使认证查询失效，不伪造本地登录成功 |
| 模块与可见性 | [module-directory.tsx](../src/core/module-directory.tsx)接收清单；[enabled-modules.ts](../src/core/enabled-modules.ts)读取后端启用表；[visibility.ts](../src/core/visibility.ts)统一判定可见、禁止与不存在，并按 `VisibilityAuth.serverConnected` 与 `ModuleManifest.requiresServerAuth` 过滤需服务器登录的远端模块 |
| 外观与应用设置 | [app-settings.ts](../src/core/app-settings.ts)管理设置查询；[appearance-bridge.ts](../src/core/appearance-bridge.ts)封装宿主注入全局的访问 |
| 错误与翻译 | [ipc-error.tsx](../src/core/ipc-error.tsx)及 [use-ipc-toast.ts](../src/core/use-ipc-toast.ts)展示稳定错误码和追踪 ID；翻译资源由使用方装配 |
| 设置 | [settings](../src/core/settings)提供参数表单、来源锁定、草稿和保存提示；分节合同见[配置与设置](settings.md) |
| 字典 | [dict](../src/core/dict)提供字典选择与显示，存储稳定值，标签随语言翻译 |
| 任务与交换 | [jobs](../src/core/jobs)提供任务链接与进度，[exchange](../src/core/exchange)提供导入导出交互；订阅和持久任务分别管理 |
| 文件与编辑 | [file-ingress](../src/core/file-ingress)处理待接入文件；[edit-sessions.tsx](../src/core/edit-sessions.tsx)与页面会话协调未保存编辑和关闭 |

`Visibility` 可限制开发者模式、权限和认证模式。缺少权限时禁止访问。未开启的开发入口按不存在处理。后端仍会检查权限。

`pnpm generate` 从 `src-tauri/release.json` 生成 [updateConfigured](../src/lib/generated/assembly.ts)。设置目录根据这个常量决定是否加入“网络与服务”。无渠道时，导航和命令目录都没有这个入口，直接访问返回 404。通用页隐藏启动检查，“关于”不加载更新面板。

“高级”只在已启用模块提供 `devPages` 或开发者模式已打开时显示开关。站内信未读数失败时只更新标题下的说明。列表失败时显示 `ErrorView` 和重试按钮，保留已加载的消息。重试会刷新列表和未读数。公告列表也可重试。

生成 DTO 和命令来自 [lib/generated](../src/lib/generated)，调用方式见[IPC](ipc.md)。通用流用 [subscribeStream](../src/lib/ipc/stream.ts)，窗口事件使用 [window-events.ts](../src/core/window-events.ts)。跨组件状态通过 props、context 或现有查询缓存传递；自定义 DOM 事件走类型化通道并使用 `deskbase:` 前缀。

## Console 外壳

当前外壳为 [ConsoleLayout](../src/shell/layouts/console.tsx)，由 [Shell](../src/shell/shell.tsx)接收导航树、品牌与标题栏插槽、模块清单、可见性上下文及设置目录。外壳不自行发现模块或导入业务注册表。

响应式按外壳容器宽度划分，断点来自 [responsive.ts](../src/kit/responsive.ts)：

| 档位 | 宽度 | 导航行为 |
|---|---|---|
| compact | 小于 720 px | 主导航放入抽屉 |
| medium | 720 至小于 1100 px | 紧凑导航，可临时展开 |
| expanded | 至少 1100 px | 可调整侧栏，保存折叠与宽度 |

容器通过 ref 和 ResizeObserver 测量，见 [use-shell-tier.tsx](../src/shell/use-shell-tier.tsx)。主辅区域按可用内容宽度调整，辅助面板空间不足时改为抽屉，不挤出不可用正文。布局边界与请求值归一化见 [workbench/layout.ts](../src/shell/workbench/layout.ts)。

导航树支持父组与叶子，命令面板合并导航、设置与模块动作，使用稳定命令 ID。应用内快捷键由 [commands](../src/shell/commands)和[绑定处理](../src/shell/shortcuts-bindings.ts)管理；只显示主窗口的系统全局快捷键见[原生能力](native.md#全局快捷键与窗口状态)。

工作台对象以带类型的对象引用恢复，不序列化组件。模块贡献解析器、对象视图和辅助面板，外壳负责标签、激活和布局；不可访问或已删除对象通过不可用回调处理。合同在 [workbench.ts](../src/core/contracts/workbench.ts)与 [ModuleManifest](../src/core/contracts/module.ts)，持久化与显示在 [workbench](../src/shell/workbench)。焦点由 ref 注册和[焦点设施](../src/shell/shell-focus.tsx)协调，路由切换后请求页面标题焦点。

顶栏用户菜单位于 [user-menu.tsx](../src/shell/user-menu.tsx)：连上 ai-native 服务器后显示当前会员昵称（无昵称时回退手机号，再无时用会员 ID），菜单里的“个人资料”优先指向 `/profile`（未连接或 `/profile` 不可打开时回退 `/account/profile`），退出动作区分“退出会员登录”与本机保护的锁定/退出。头像经 `safeAvatarUrl` 校验，支持 Rust 侧下发的安全 `data:image/{png,jpeg,webp,gif};base64,...`（受生产 CSP `img-src 'self' data:` 限制，外部头像由 `profile` 模块在 Rust 侧拉取校验后转 `data:` URL，不放宽 CSP；加载失败自动回退首字母头像）。

## 视觉子系统与主题

`src/visual/` 只由 app 挂载两处：[styles.css](../src/app/styles.css) 导入 `../visual/styles.css`，[外观分节](../src/app/settings/appearance-section.tsx)使用 `<ThemeSettings />` 与 `useReducedMotion`。删掉这两处和整个目录，应用退回只有默认外观的朴素版；配置里的 `ui.theme_style` 与 `ui.accent` 随之不再生效，可一并从 desktop 删除。

一个主题由两样东西组成：

- `themes/<id>/theme.css`：放在 `@layer appearance-themes`，浅色块 `:root[data-theme-style="<id>"]`、深色块 `:root.dark[data-theme-style="<id>"]`。只改语义令牌与视觉样式，不改结构与交互，不用 `!important`；同时在 [styles.css](../src/visual/styles.css) 提供对应的 `[data-theme-thumb="<id>"]` 缩略图样张。
- 在 [registry.ts](../src/visual/themes/registry.ts) 登记，并加两种语言的 `visual.theme.<id>` 名称与 `.description` 说明。

新增主题还要在 desktop 的 `ThemeStyle`（[appearance.rs](../crates/desktop/src/config/appearance.rs)）与原生底色表（[chrome.rs](../crates/desktop/src/native/chrome.rs)）各加一项，运行 `pnpm generate`，并在首屏脚本 [appearance.js](../public/appearance.js) 的取值表里加上。[registry.test.ts](../src/visual/themes/registry.test.ts) 会核对注册表与生成列表一致、双语名称说明齐全、标准主题底色与原生底色一致及强调色主色文字对比度不低于 4.5:1。

## 模块页面与演示中心

业务页面和查询放在自己的模块目录，清单贡献路由、导航、设置、标题栏小组件、文件目标及工作台能力，见[模块](modules.md#前端清单)。懒加载组件、可见性和对象合同由 core 提供，业务实现不写进 shell。

demo 的演示中心由 [manifest.ts](../src/modules/demo/manifest.ts)贡献开发页，开发时先运行 `pnpm preset full`，再到“设置 → 高级”打开开发者模式；业务样板及测算页还受权限和后端模式校验。它展示组件、页面模板、标准明暗、布局行为和真实样板数据用法。

页面和规则目录位于 [pages.json](../src/modules/demo/showcase/pages.json)与 [rules.json](../src/modules/demo/showcase/rules.json)，分类目录在 [catalog](../src/modules/demo/showcase/catalog)，运行示例在 [examples](../src/modules/demo/showcase/examples)。演示页使用同一套 kit 和 core，不另建演示专用基础组件。

增加组件演示时，同时登记分类、示例与相关页面；需要真实数据交互时复用模块用例和生成命令。裁剪 demo 时连同清单、演示目录和专属翻译一起移除，kit 和 core 的公共实现不随之删除。

## app 组合根

入口必须使用宿主初值，不生成默认设置。[src/main.tsx](../src/main.tsx)经外观桥的 `getInitialSettings()` 读取设置；缺失时抛出 `Host initial settings are required`，显示启动错误而不启动路由。实现见 [appearance-bridge.ts](../src/core/appearance-bridge.ts)。[bootstrap.tsx](../src/app/bootstrap.tsx)的 `startApp()` 初始化语言、设置查询缓存和 hash 路由；[index.html](../index.html)在入口模块前同步加载 [public/appearance.js](../public/appearance.js)，校验宿主的外观设置（颜色模式、主题、强调色、密度、动效），在首屏写到 `<html>` 并建立外观桥。

模块只在唯一注册表 [module-registry.ts](../src/app/module-registry.ts)的 `manifests` 数组登记；新增模块时，app 内只需在此导入并加入清单，其路由、导航、设置及其他贡献从清单派生。组合根经 [ModuleDirectoryProvider](../src/core/module-directory.tsx)向 core 下发目录，并在 [app.tsx](../src/app/app.tsx)通过 props 向 Shell 传入清单、启用表、可见性上下文、导航树和设置目录；下层不反向导入注册表。

外层按 `QueryClientProvider` → `ModuleDirectoryProvider` → `RouterProvider` 嵌套，分别提供查询缓存、模块目录和路由，见 `bootstrap.tsx`。正常应用树在 `app.tsx` 中由外到内如下，认证门控通过且有活动用户后才挂载编辑与业务界面：

| 组件 | 职责与实现 |
|---|---|
| `WindowChromeProvider` | 窗口外观、控件状态、窗口事件订阅与关闭握手，见 [window-chrome.tsx](../src/shell/window/window-chrome.tsx) |
| `AuthGate` | 本机保护的初始化、登录、解锁及恢复流程，认证通过后放行子树，见 [auth-gate.tsx](../src/modules/account/auth-gate.tsx) |
| `ServerGate` | 启用 `server` 时恢复会员会话或展示登录页。只预填手机号，登录后传入 `ServerSession`。见 [server-gate.tsx](../src/modules/server/server-gate.tsx) |
| `EditSessionsProvider` | 按身份管理编辑会话，协调未保存编辑的导航阻止与原生关闭，见 [edit-sessions.tsx](../src/core/edit-sessions.tsx) |
| `SettingsDraftProvider` | 跨分节草稿、应用与丢弃，并登记设置编辑会话，见 [drafts.tsx](../src/core/settings/drafts.tsx) |
| `FileIngressProvider` | 待接入文件、可见目标筛选、领取与页面交接，见 [file-ingress/index.tsx](../src/core/file-ingress/index.tsx) |
| `Shell` | 承接组合根输入，装配布局、导航、命令与工作台，正文挂载应用路由，见 [shell.tsx](../src/shell/shell.tsx) |

应用使用 hash 路由：`/` 为首页，`/settings/:section?` 为设置页，省略分节时转到首个可见分节。清单路由与开发页由 `moduleRoutes()` 展开，全部经 `ModuleGate` 后才加载组件；未匹配路径显示 404。实现见 [routes.tsx](../src/app/routes.tsx)与 [settings.tsx](../src/app/settings.tsx)。

门控必须区分不存在、禁止、等待与失败。[ModuleGate](../src/app/module-gate.tsx)先检查模块启用，再检查本机认证，声明了 `requiresServerAuth: true` 的模块还会检查 `server` 模块已启用且当前服务器会话处于已连接状态；开发路由还等待设置。所需查询 pending 时显示加载状态，error 时显示 IPC 错误；模块禁用或开发入口关闭显示 404，无活动认证、认证模式不符、本机权限不足，或未启用 `server` 模块 / 未连接服务器会话显示 403。只有可见时才调用懒加载工厂，后端鉴权仍是最终边界。

根错误页仅公开固定恢复标识、`app.ui.failed` 和随机追踪 ID；复制失败时显示同一安全摘要，不回显原始异常，并提供显式重载，见 [RootError](../src/app/root-error.tsx)。错误页重新挂载窗口外观 provider 接管订阅与关闭，旧通道回调失效；无编辑会话接管 `close_edit` 时，以 `app_window_edit_decide` 确认请求，但不发布虚假的 clean 状态，宿主仍按已知未保存或保存中状态拒绝退出。关闭握手见 `window-chrome.tsx`。
