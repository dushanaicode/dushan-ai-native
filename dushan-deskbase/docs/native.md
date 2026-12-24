# 原生能力

原生策略和状态合同位于 [crates/desktop/src/native](../crates/desktop/src/native)，Tauri 与系统适配位于 [src-tauri/src/native](../src-tauri/src/native)。只有宿主依赖 Tauri，前端通过[类型化命令](ipc.md)访问原生能力，不直接操作系统注册项或插件。

## 窗口、标题栏与关闭

主窗口 label 为 `main`。宿主先按设置创建隐藏窗口，注入首屏快照并同步明暗，页面加载完成后显示；超过十秒会触发显示期限。`window.titlebar` 支持 `native` 与 `hidden`；隐藏时由 shell 绘制窗口控件，macOS 保留其平台标题栏适配。见 [window.rs](../src-tauri/src/window.rs)与 [chrome.rs](../src-tauri/src/native/chrome.rs)。

最小化、最大化、拖动、关闭与窗口状态订阅使用 control 命令，登录页和维护期间仍可操作。宿主校验主窗口，前端通过[窗口外框](../src/shell/window/window-chrome.tsx)与[窗口控件](../src/shell/window/window-controls.tsx)接入。原生事件状态由 [WindowControls](../crates/desktop/src/native/window_controls.rs)统一协调，不能靠查询 DOM 猜测窗口状态。

`window.close_action` 有三种取值：`ask` 询问、`tray` 隐藏到托盘、`exit` 退出。隐藏到托盘必须同时设置 `tray.enabled = true`；配置校验拒绝不一致组合，托盘开关与关闭动作作为一组更新。托盘创建失败时不能把隐藏行为当作成功，实际可用状态由[托盘合同](../crates/desktop/src/native/tray.rs)返回。

关闭还经过编辑状态协调，存在未保存内容时请求前端决策，见 [window_controls.rs](../crates/desktop/src/native/window_controls.rs)与 [edit-sessions.tsx](../src/core/edit-sessions.tsx)。托盘“退出”、窗口退出和系统退出共用 [ExitController](../crates/desktop/src/native/exit.rs)：先关闭准入，再取消流、停止原生事件和任务、排空操作，按顺序释放模块、数据库及日志。回调只发起异步退出，不阻塞系统事件线程。

## 单实例与再次启动

宿主安装单实例插件，再次启动向已有进程传递显示意图和文件接入请求。二次启动显式指定的状态根必须与当前实例匹配；回调只解析可观察的命令行参数，不读取第二个进程的环境变量。已有窗口被显示和聚焦不代表会话已解锁。实现见 [application.rs](../src-tauri/src/application.rs)、[窗口二次启动处理](../src-tauri/src/window.rs)与 [instance.rs](../crates/desktop/src/native/instance.rs)。

系统文件参数、拖入文件和应用 URI 先进入[文件接入队列](../crates/desktop/src/file_ingress.rs)，再由前端选择匹配的已启用模块目标。不能把再次启动参数直接交给业务读取任意路径，见[数据](data.md#本机文件)。

## 自启与安装标记

`autostart.enabled` 是期望值；API 同时返回系统登记、启动审批与实际生效判断。期望启用不等于系统实际允许，Windows 的禁用审批不能由应用重写。

只有正式安装、未显式指定状态根且非开发运行才进入产品自启范围。Windows 与 Linux 检查可执行文件旁可读的普通文件 `deskbase-installed.marker`；macOS 检查实际应用包结构。当前标记检查不解析内容；开发构建旁放一个同名目录不算已安装。范围不支持时不构造或探测系统自启登记。实现见 [autostart_scope.rs](../src-tauri/src/native/autostart_scope.rs)与 [AutostartScope](../crates/desktop/src/native/autostart.rs)。

自启变更包含系统登记、配置落盘和失败补偿；补偿失败会在返回状态中标为退化，不能只把开关画成成功。系统适配分别位于 [Windows](../src-tauri/src/native/autostart_registry.rs)、[macOS](../src-tauri/src/native/autostart_macos.rs)、[Linux](../src-tauri/src/native/autostart_linux.rs)。

## 全局快捷键与窗口状态

`shortcuts.show_main` 只绑定显示主窗口，空字符串表示关闭。解析复用插件及平台保留键规则；首次按下触发显示，按住重复事件不反复执行，且不会解锁账号。变更按注册事务保存，冲突返回 `app.shortcut.conflict`；不支持的平台环境返回实际状态，不能把配置值视为已注册。详见 [shortcuts.rs](../crates/desktop/src/native/shortcuts.rs)及[宿主适配](../src-tauri/src/native/shortcuts.rs)。应用内的命令快捷键由前端单独管理，见[前端](frontend.md)。

`window.restore_state` 控制窗口位置与大小恢复，状态文件为状态根的 `window-state.json`。API 区分首次运行、已恢复、关闭恢复和失败；`app_window_state_reset` 重置保存状态。位置校验、显示器变化与写入通过已有窗口状态适配完成，见 [window_state.rs](../src-tauri/src/native/window_state.rs)。

## 桌面通知

桌面通知的设备总开关为 `notify.desktop`，由宿主端口读取；任务完成、免打扰时段、前台窗口是否弹出及站内 toast 偏好归 notify 参数。站内通知和桌面投递状态分别记录，桌面失败不应被显示为整个任务失败。

模块只依赖 [DesktopNotifier](../crates/module-notify/src/desktop.rs)端口，系统调用由 [notification.rs](../src-tauri/src/notification.rs)执行；失去窗口焦点事实时按抑制策略处理。测试发送结果通过 `notify_test_send` 返回实际投递情况，不承诺操作系统必然展示。参数及完成钩子见 [notify 声明](../crates/module-notify/src/lib.rs)。禁用 notify 会移除其运行期完成钩子，不影响任务核心执行。

## HTTP 代理

配置显式选择 `network.proxy_mode` 为 `direct` 或 `manual`；端点与是否认证分别由 `network.proxy_endpoint`、`network.proxy_auth` 指定。应用 HTTP 客户端不继承通用代理环境变量，精确回环目标直连。

端点只接受无用户凭据、路径、查询和片段的 HTTP/HTTPS 地址；HTTP 代理仅允许精确回环地址。认证信息整体存入秘密键 `network.proxy_credentials`，设置仅返回是否设置与来源。关闭代理只切换模式并保留端点和凭据，显式清除动作才删除凭据。

配置与秘密在同一设置操作中读取或更新，失败执行补偿；补偿失败返回 `app.network.compensation_failed`。手动代理缺少必要凭据会报错，不回退直连。合同见 [network.rs](../crates/framework/src/network.rs)和[代理设置事务](../crates/desktop/src/network.rs)。数据库与 Redis 使用各自连接与 TLS 设置，不经 HTTP 代理。

## 更新器

更新器负责检查、下载、验签和安装。[src-tauri/release.json](../src-tauri/release.json) 默认为 `null`。此时程序不联网检查更新，设置页隐藏启动检查开关、“关于”里的更新区和“网络与服务”分节。要启用更新，请填写 `productId`、`channel`、`endpoints`、`downloadHosts`、`target` 和发布者 minisign 公钥，见[构建 Windows 安装包](release.md#自动更新与分发)。每次修改后运行 `pnpm generate`，再重新构建。

取消渠道前先关掉启动检查，再把 `release.json` 改回 `null`。如果状态目录的 `config.toml` 还留着 `updater.check_on_start = true`，启动会报 `app.update.unconfigured`。把它改成 `false` 再启动。

发行源与公钥来自编译时唯一发行配置，生产入口不接受界面传入任意 URL、公钥或安装包路径。配置校验绑定产品、渠道、目标、HTTPS 端点及精确下载主机；只跟随到 `downloadHosts` 中主机的跳转，协议不得变化，最多 5 次（GitHub Releases 的下载地址会从 `github.com` 跳到 `release-assets.githubusercontent.com`）。清单上限 1 MiB，下载上限 250 MiB，仅接受高于当前版本的候选，必须通过 minisign 及签名版本匹配，禁止降级。

检查时保存代理快照与候选，下载沿用同一快照。候选 ID 绑定主体和窗口，安装只接受已验证候选；安装走维护准入，完成命令日志并关闭全部应用资源后才运行安装器或重启。安装失败保留停止状态，不恢复业务入口。实现见 [Updater](../crates/desktop/src/native/updater.rs)、[宿主 driver](../src-tauri/src/native/updater.rs)与[发行校验](../src-tauri/src/native/updater/release.rs)。

## 使用与派生

前端以 `app_native_settings_get` 获取配置来源和系统观察结果，通过 `app_native_settings_update` 提交具体类别变更；公共界面设置、网络设置和窗口动作各走其专用命令。展示失败或退化时同时保留错误码和追踪 ID。

派生项目扩展原生能力时，先把策略、状态和可测试端口放在 desktop，再在宿主实现系统适配并注册关闭动作；前端只消费类型化合同。需要裁剪时同步移除设置 DTO、命令、宿主装配和对应界面，再重新生成合同，不在内核保留产品专用开关。

## 平台

### 当前状态

- **Windows**：本版在 Windows 10 x64（19044）上完成了开发构建，10 个 WebView2 真实窗口场景全部复验通过。Windows 11 x64 是目标平台，尚未实测。本版未构建 Windows 安装包（NSIS）。依赖正式安装的开机自启和默认未配置的自动更新不在开发构建实测范围内。
- **macOS**：桌面能力与 `SMAppService` 登录项、叠加标题栏、模板托盘图标的适配代码已就位（静态），未在 Mac 上编译与实机验收。
- **Linux**：代码已包含 XDG 自启（[autostart_linux.rs](../src-tauri/src/native/autostart_linux.rs)）等条件编译适配（静态），未在 Linux 桌面环境编译与实机验收。
- **iOS**：移动端入口已收进库（[src-tauri/src/lib.rs](../src-tauri/src/lib.rs) 标注 `#[cfg_attr(mobile, tauri::mobile_entry_point)]`，[src-tauri/Cargo.toml](../src-tauri/Cargo.toml) 声明 `staticlib` / `cdylib` / `rlib`；桌面端仍由 [src-tauri/src/main.rs](../src-tauri/src/main.rs) 启动以保留 Windows 资源清单链接），仅桌面可用的插件与调用已通过 `#[cfg(desktop)]` 和条件依赖隔开，前端在移动平台也会隐藏桌面专属设置和窗口控件。尚未生成 iOS 工程，也未在 Mac 上编译或测试。

### 仅电脑端提供的功能

下列能力只在 Windows、macOS、Linux 桌面端编译和展示，移动端不引入对应插件、不展示对应设置项和入口（仅说明编译与界面门控，不代表各平台或可选能力均已实测）：

- **系统托盘与关闭到托盘**：`tauri` 的 `tray-icon`、`image-png` 特性，[tray.rs](../src-tauri/src/native/tray.rs)，以及“设置 → 通用”中的托盘开关与关闭行为；
- **全局快捷键**：`tauri-plugin-global-shortcut`、[shortcuts.rs](../src-tauri/src/native/shortcuts.rs)，以及“设置 → 通用”中的全局快捷键分组；
- **开机自启**：Windows 注册表、macOS `SMAppService`、Linux XDG 自启适配与“设置 → 通用 → 启动”里的自启项（须满足上文正式安装等条件才进入产品自启范围）；
- **单实例与二次启动**：`tauri-plugin-single-instance` 与 [window.rs](../src-tauri/src/window.rs) 的二次启动参数转交；
- **应用内自动更新**使用 `tauri-plugin-updater` 和 [updater.rs](../src-tauri/src/native/updater.rs)。没有更新渠道时，启动检查开关、更新面板和网络代理分节都隐藏。iOS 应用走 App Store 或 TestFlight 分发。
- **窗口状态恢复与桌面窗口控件**：`tauri-plugin-window-state`、[window_state.rs](../src-tauri/src/native/window_state.rs)、标题栏模式切换、窗口位置恢复/重置及自定义最小化/最大化/关闭按钮。

系统通知、文件选择器、路径/链接打开、应用内快捷键、本地数据库和服务器登录仍按跨平台路径保留。

### 在 Mac 上继续构建 macOS 与 iOS

在配备 Xcode 的 macOS 机器上准备与 `rust-toolchain.toml` 一致的 Rust 工具链、Node 24 与 pnpm 后，进入 `dushan-deskbase/` 执行：

1. **安装依赖与检查**：先安装苹果目标（如 `rustup target add aarch64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim`），再运行 `pnpm install --frozen-lockfile`。
2. **macOS 编译与验证**：运行 `pnpm check`、`pnpm test`、`pnpm dev` 与 `pnpm build`，重点核对叠加标题栏拖拽、托盘图标模板渲染、`SMAppService` 登录项及钥匙串读写。
3. **初始化并运行 iOS 工程**：
   - 运行 `pnpm exec tauri ios init`，生成 `src-tauri/gen/apple/` Xcode 工程（`src-tauri/gen/` 默认由 Git 忽略）；
   - 在 `src-tauri/tauri.conf.json` 的 `bundle.iOS` 或 Xcode 工程里填入 Apple 开发者团队 ID（`developmentTeam`）与签名配置；
   - 运行 `pnpm exec tauri ios dev` 在模拟器或真机上联调，确认无误后运行 `pnpm exec tauri ios build` 构建安装包。
4. **首次 iOS 联调需额外核对**：
   - iOS 凭据存储：当前 [secret/mod.rs](../crates/framework/src/secret/mod.rs) 仅对 Windows、macOS、Linux 启用 `keyring`，iOS 端需补接苹果 Keychain 后端，否则服务器令牌无法写入系统凭据库；
   - `tauri::mobile_entry_point` 会展开 `#[unsafe(no_mangle)]` 导出 `start_app`，首次在 iOS 目标编译时需确认与工作区 `unsafe_code = "forbid"` lint 的配合；
   - 按 iOS 审核要求补齐通知、文件访问等系统权限用途说明（`Info.plist`）。
