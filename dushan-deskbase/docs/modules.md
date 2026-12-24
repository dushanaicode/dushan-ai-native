# 模块与装配

Dushan DeskBase 的模块由宿主显式装配。后端声明决定模块能力与数据合同，前端清单贡献界面；二者通过生成合同对应，目录是否存在不代表模块已启用。

## 内置模块

| 模块 | 职责 | 模块依赖 | 所需内核能力 | 可禁用 |
|---|---|---|---|---|
| account | 本机所有者保护（可选）、本地会话与应用锁 | 无 | 无 | 否 |
| notify | 本机站内通知、桌面投递、任务完成通知 | account | job | 是 |
| files | 本机文件列表、预览、保存副本与回收入口 | account | file | 是 |
| devtools | 任务检查、取消、重试、人工处置及计划检查 | account | job | 是 |
| demo | 样板数据、附件、导入导出、测算与演示中心 | account | job、exchange、file | 是 |
| server | 会员登录、退出、自动恢复会话和“会员账号”设置分节 | account | 无 | 是 |
| profile | 会员资料读写（保存后刷新会话快照）、头像上传与清空、按策略经短信验证码改密、等级与经验、积分流水、每日签到、登录设备查看及退出其他所有设备 | account、server | 无 | 是 |
| inbox | 会员站内信分页筛选、详情查看、单条与全部已读、顶栏未读角标 60 秒轮询与新消息本地桌面通知 | account、server | 无 | 是 |
| announcement | 会员通知公告分页检索与详情查看（前端声明 `requiresServerAuth: true`，最小远端查询模块示例） | account、server | 无 | 是 |
| customerservice | 登录会员在顶栏发起咨询、排队或留言，查看连续历史并重新咨询。关闭窗口时释放实时订阅与草稿 | account、server | 无 | 是 |
| pay | 会员查看订单、提交支付、同步订单状态和关闭订单 | account、server | 无 | 是 |
| trade | 浏览商品、下单、查看订单、取消订单、确认收货和申请退款 | account、server、pay | 无 | 是 |

内置的 12 个模块都在[宿主声明表](../src-tauri/src/modules.rs)里。各模块的 `DECLARATION` 列出依赖和能力。
[account](../crates/module-account/src/lib.rs)、[notify](../crates/module-notify/src/lib.rs)、[files](../crates/module-files/src/lib.rs)、[devtools](../crates/module-devtools/src/lib.rs)、[demo](../crates/module-demo/src/lib.rs)、[server](../crates/module-server/src/lib.rs)、[profile](../crates/module-profile/src/lib.rs)、[inbox](../crates/module-inbox/src/lib.rs)、[announcement](../crates/module-announcement/src/lib.rs)、[customerservice](../crates/module-customer-service/src/lib.rs)、[pay](../crates/module-pay/src/lib.rs)。
demo 的业务用例还要求开发者模式；启用模块本身不解除此限制。要接入新的 ai-native 后端业务模块，直接参考[接入一个 ai-native 后端模块](backend-module.md)（写操作与上传看 `profile`，最小远端查询模块看 `announcement`）。

未开启本机登录保护（`auth.mode = "none"`）时，`account` 仍提供本机所有者身份，界面命令不会以系统身份执行。登录 ai-native 服务器由服务器连接模块独立负责，不与本机保护混用。业务模块只依赖 `deskbase-framework`、`deskbase-module-account` 与 `deskbase-backend`（`deskbase-backend` 自身只依赖 `deskbase-framework`），模块之间不互相导入；原生适配留在宿主。[分层规则](architecture.md)定义编译依赖方向。

## 后端声明与扩展合同

[ModuleDeclaration](../crates/framework/src/module/mod.rs)集中声明下列内容：

| 项 | 合同 |
|---|---|
| 身份、版本、依赖、内核能力 | 模块 ID 唯一；依赖必须注册且无环；启用模块的依赖必须启用；所需能力必须可用 |
| 权限 | 声明本模块拥有的权限键；命令和任务引用已声明权限 |
| 迁移、错误码 | 迁移按模块和版本归属；错误码为三段，模块错误使用模块前缀 |
| 参数 | 声明类型、默认值、分组、排序、读写权限和生效时机，见[配置与设置](settings.md) |
| 任务与计划 | 任务类型必须各有一个处理器；计划引用已声明的任务类型，见[数据](data.md) |
| 字典 | 声明稳定值及语义色；显示标签通过翻译获得，不能把标签作为持久值 |
| 文件用途 | 声明用途代码与允许的扩展名；业务保存文件 ID，见[本机文件](data.md#本机文件) |
| 消息键 | 声明后端输出的业务消息键；生成器另行收集字典、参数和文件用途的派生文案键 |

[ModuleRegistry](../crates/framework/src/module/mod.rs)校验全部编译模块，按依赖拓扑启动启用模块，并按相反顺序关闭已成功启动的模块。启动失败时回收已经启动的模块。
运行前通过 [ModuleExtensions](../crates/framework/src/module/extensions.rs)收集并冻结任务处理器、任务完成钩子及身份扩展。活动身份解析、命令权限检查、后台权限查询三个槽各须恰好一个启用的提供者；缺失或重复都会启动失败。当前由 account 提供。任务完成钩子可以为空，按模块拓扑和模块内顺序执行。

宿主的两个装配入口位于 [src-tauri/src/modules.rs](../src-tauri/src/modules.rs)：声明数组供合同生成及数据库工具读取，运行注册表供应用启动使用。含原生文件选择交接的任务处理器由宿主补入，再与模块处理器一起校验。不能只删注册数组而留下启动时的直接服务引用。

## 前端清单

[ModuleManifest](../src/core/contracts/module.ts)定义路由、导航、开发页、设置分节、标题栏小组件、命令面板动作、工作台对象与辅助面板、文件接入目标，以及可选的顶层字段 `requiresServerAuth?: true`。实现放在各模块的清单，例如 [profile 清单](../src/modules/profile/manifest.ts)、[announcement 清单](../src/modules/announcement/manifest.ts)与 [demo 清单](../src/modules/demo/manifest.ts)。页面组件通过字面量路径懒加载。

`requiresServerAuth` 只能声明在模块清单顶层，取值必须为布尔字面量 `true`（由 [check-assembly.mjs](../scripts/check-assembly.mjs) 静态校验）。[visibility.ts](../src/core/visibility.ts) 通过 `isModulePermitted` 将其与当前服务器连接状态 `VisibilityAuth.serverConnected` 匹配：

- 声明了 `requiresServerAuth: true` 的模块，仅在已连接 ai-native 服务器会员会话（`serverConnected === true`）时放行；
- 未声明 `requiresServerAuth` 的模块（含所有本机模块）不受影响；
- 导航树、路由守卫（[ModuleGate](../src/app/module-gate.tsx)，未启用 `server` 或未连接时返回 403）、顶栏小部件、工作台面板、命令面板、设置分节和文件接入目标均统一按 `isModulePermitted`（及路由守卫的会话校验）过滤。

清单只描述贡献，不替代服务端鉴权。前端同时结合模块启用、本机认证模式与本机权限、服务器连接状态（`requiresServerAuth`）及开发者模式判定可见性，后端仍独立鉴权（未登录或令牌失效返回 `backend.auth.session_expired`，无权访问返回 `backend.auth.permission_denied`）。模块注册表由组合根读取，经 [ModuleDirectoryProvider](../src/core/module-directory.tsx)或 props 下发给消费者；shell、core 和其他模块不反向导入注册表。详见[前端](frontend.md)。

## 预设与运行时禁用

[产品配置](../config.toml)编译进安装包。打包前在这里设置 `server.url` 和需要启用的模块。默认关闭 `demo`、`devtools` 和 `files`。

`presets/*.toml` 只用来创建开发状态目录的 `config.toml`。三个预设逐个写明了 12 个模块的开关，都不写地址。状态目录的同名设置优先于产品配置。改产品配置不会改变生成的 `PRESET_CATALOG`。

| 预设 | 启用模块 | 本机保护（`auth.mode`） | 标题栏 |
|---|---|---|---|
| minimal | `account`（其余 11 个模块显式关闭） | none | native |
| tool | `account`、`notify`（其余 10 个模块显式关闭） | none | native |
| full | 全部 12 个内置模块 | login | hidden |

`profile`、`inbox`、`announcement`、`customerservice`、`pay`、`trade` 这 6 个模块依赖 `server`。`trade` 还依赖 `pay`。关闭支付时也要关闭交易。

三种预设默认均使用标准主题的系统明暗、启用托盘、关闭窗口时每次询问隐藏到托盘或退出，禁用自启。配置见 [presets](../presets)，生成目录见 [assembly.ts](../src/lib/generated/assembly.ts)。

```powershell
pnpm.cmd preset tool
pnpm.cmd dev
```

`pnpm preset` 默认写入 `Temp/dev-state/config.toml`；目标已存在时拒绝覆盖。用 `pnpm.cmd preset minimal --state-root Temp/custom-state` 可创建另一状态目录的配置，再用桌面程序的 `--state-root` 启动它。`pnpm dev` 固定使用默认开发状态目录。命令解析见 [scripts/preset.mjs](../scripts/preset.mjs)。

开发时要看演示和排查页，先运行 `pnpm preset full`，再启动开发窗口，在“设置 → 高级”打开开发者模式。已有开发配置时，直接修改相应开关。例如，以下设置会关闭演示模块。

```toml
[modules.demo]
enabled = false
```

未指定开关的已编译模块默认启用。`pnpm check`、启动和恢复预检共用[配置检查](../src-tauri/src/modules.rs)。启动时配错开关，弹窗会显示 `app.config.invalid` 和出错的项。

- 写了不存在的模块 `typo`，会指出 `modules.typo`。
- 关掉核心模块 `account`，会指出 `modules.account.enabled`。
- 关掉 `pay` 却开着 `trade`，会指出 `modules.trade.enabled`。请一起关闭 `trade`，或重新启用 `pay`。

界面通过 `app_modules_list` 读取生效结果，见 [enabled-modules.ts](../src/core/enabled-modules.ts)。禁用模块的命令返回 `app.module.disabled`。

禁用不会删除表、迁移、权限或其他声明；所有编译模块的迁移仍参与校验和升级。只冻结启用模块的运行实现。要减小发布体积，需要物理裁剪。

要做纯本机应用，关闭 `server` 和依赖它的 6 个模块，否则启动会报错。

```toml
[modules.server]
enabled = false

[modules.profile]
enabled = false

[modules.inbox]
enabled = false

[modules.announcement]
enabled = false

[modules.customerservice]
enabled = false

[modules.pay]
enabled = false

[modules.trade]
enabled = false
```

已有同名配置段时，直接修改其中的开关，不要重复添加。

## 物理裁剪一个模块

以可选模块 demo 为例，派生或裁剪模块时应完成以下同步修改：

1. 先备份现有状态；核查归档与数据库是否含该模块的迁移。移除声明后，这些记录会成为未知迁移，不能将含它们的原状态目录直接当作可启动状态；数据保留或迁移须单独处理，见[迁移合同](data.md#数据库与迁移)。
2. 移除 [modules.rs](../src-tauri/src/modules.rs)中的声明和运行注册、[boot.rs](../src-tauri/src/boot.rs)中的构造与启动装配、[state.rs](../src-tauri/src/state.rs)中的服务持有及其他直接消费者；同时处理 [exchange.rs](../src-tauri/src/exchange.rs)中的宿主任务处理器。
3. 从唯一命令清单 [list.rs](../src-tauri/src/commands/list.rs)移除该模块命令，删除对应命令适配及 [contract.rs](../src-tauri/src/contract.rs)中的类型导出。删除后端模块目录，并更新 [Cargo.toml](../Cargo.toml)和[宿主 Cargo.toml](../src-tauri/Cargo.toml)中的成员与依赖。
4. 从前端唯一注册表 [src/app/module-registry.ts](../src/app/module-registry.ts)移除该模块清单的导入与数组项，再删除前端模块目录；清除其翻译、专属测试及显式引用。不让 shell 或其他模块接管被裁模块的业务逻辑。
5. 从[产品配置](../config.toml)和全部[预设](../presets)删掉该模块配置，避免未知模块启动错误。运行 `pnpm generate` 重建命令、权限、参数、字典、错误码、装配目录和窗口 ACL；生成物不手改，见[命令](ipc.md#生成合同)。
6. 用新的独立状态目录验证启动、剩余模块和预设，运行相关定向测试与 `pnpm check`。逐项搜索被移除模块的 crate、服务类型、命令及清单引用，确认没有残留消费者。

demo 比上面 6 步多几处：演示中心有自己的检查脚本，宿主的导入导出任务处理器和两组宿主测试只为它服务。完整清单见[派生指南](derive.md#4-删一个模块demo)。

account 是当前身份提供者，不能照此直接删除；替换它需要同时实现三个必需身份槽及现有消费者的身份合同。
