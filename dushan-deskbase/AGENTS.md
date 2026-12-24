# Dushan DeskBase 协作规则

Dushan DeskBase 是 `dushan-ai-native` 的桌面端（位于 `dushan-deskbase/`，技术栈 Rust + Tauri 2 + React / TypeScript）：个人在自己电脑上安装并登录到 ai-native 服务器使用，也支持按模块扩展后端业务。本文件只写短规则，每条一行；合同细节见 `docs/`。

## 工作方式

- 若存在本地协作总线 `.docs/`（Git 忽略），先读其 README、STATUS 与相关决定，再核对分支和工作区。
- 在 `dushan-ai-native` 仓库的 `dushan-deskbase/` 目录开发；提交只署渡山源码，不加 AI 署名，只在本地提交，推送、打标签与发版由维护者决定；不强推、不传播删除。
- 后端地址、模块开关、更新渠道这类由打包的人决定的内容写在产品配置里，不做成界面输入项。没配置的功能不在界面上显示。
- 采用满足需求的最小改动；按明确契约实现，不加推测性默认值、兼容入口、旧名别名或无消费者的抽象。
- 新增依赖须宽松许可且发布满 14 天，先报告库名、用途、维护情况与许可再加；npm 直接依赖用精确版本。
- 凭据、运行数据和私钥不得进入源码、提交或日志。

## 分层（正文见 [docs/architecture.md](docs/architecture.md)）

- 前端按 lib → kit → core → visual / shell / modules → app 单向依赖；`import type` 也算依赖（[前端合同](docs/frontend.md)）。
- 模块之间不互相导入；模块注册表只由 app 读取，经 props 或 context 下发（[模块与装配](docs/modules.md)）。
- `window.__DESKBASE_*__` 在 `src/` 下只出现在外观桥 `src/core/appearance-bridge.ts` 及其同名测试中，其余代码经外观桥读取。
- shell、app、modules 不用 `document.querySelector` 等 DOM 查询驱动焦点或状态；例外登记在 check-structure 白名单并写明原因。
- 自定义 DOM 事件经类型化事件通道收发，事件名用 `deskbase:` 前缀。
- Rust：只有宿主 `src-tauri` 依赖 `tauri*`；framework 不依赖任何 `deskbase-*`；模块只依赖 framework、account 与 `deskbase-backend`，彼此不互导，跨模块复用经宿主端口桥接（[模块声明](docs/modules.md#后端声明与扩展合同)）。
- backend（`deskbase-backend`，目录 `crates/backend`）是调用 ai-native 接口的统一入口，只依赖 framework；网络请求留在 Rust 侧，访问令牌仅存内存，刷新令牌存系统凭据库，令牌不进网页（[接入后端模块](docs/backend-module.md)、[连接服务器](docs/server.md)）。
- framework 内部按架构文档的模块顺序单向引用，汇总（错误码、内置字典）只在 module；不含产品身份与应用语义。
- desktop（deskbase-desktop）承载配置文件模型与设置合同，不依赖 Tauri，只被宿主依赖（[配置与设置](docs/settings.md)、[原生能力](docs/native.md)）。
- 单个函数不超过 300 行，测试代码除外；本文件总量不超过 30KB、单行不超过 300 字。

## 命名

- 产品名 Dushan DeskBase（不起中文名，界面与文档统一用 DeskBase）；程序 `dushan-deskbase`；identifier `com.dushan.deskbase`。身份唯一来源是 `src-tauri/tauri.conf.json`。
- 代码代号 `deskbase`（identifier 最后一段）：crate 用 `deskbase-*`，`crates/` 下的 package 名为 `deskbase-` 加目录名；环境变量 `DESKBASE_*`；前端全局变量 `__DESKBASE_*__`。
- 品牌拼音（渡山）只许以产品身份的形式出现（identifier、程序名、产品名），另有 check-structure 里登记的账号、仓库与出处；旧项目的标识一律不得出现。

## 工程

- 技术栈：Rust stable ≥ 1.98（edition 2024）、Tauri 2、React 19、TypeScript strict、Vite、Tailwind CSS 4；Node 24，pnpm 固定 11.16.0。
- 平台：代码按跨平台编写，托盘、全局快捷键、自启、单实例、更新器等仅电脑端能力用 `#[cfg(desktop)]` 与条件依赖隔开；当前仅在 Windows 验证（[平台支持](docs/native.md#平台)）。
- 命令：`pnpm dev` 开发窗口，`pnpm build` 构建可执行文件，`pnpm check` 全部检查，`pnpm test [目标...]` 单元测试，`pnpm preset` 创建预设配置，`pnpm rename` 派生时改名（[派生](docs/derive.md)），`pnpm bundle` 打 Windows 安装包（[安装包](docs/release.md)）；PowerShell 用 `pnpm.cmd`。
- 自动化代理先加载 `node scripts/environment.mjs` 输出的隔离环境，再运行 pnpm 或 cargo；不重写 HOME 或 USERPROFILE。
- 构建输出与缓存放 `Temp/`；Tauri 固定生成的 `src-tauri/gen/` 是唯一例外，已被 Git 忽略。
- 测试辅助放在能提供它的最低一层，命名为 `*.test-support.ts(x)`。
- Rust 生产代码不用 `unwrap`、`expect`、`panic!`、`unreachable!`、`todo!`、`unimplemented!`（Clippy 拦截）；确属不变量的用 `#[expect(lint, reason = "…")]`，不用 `#[allow]`。
- 错误码一律三段 `<所属>.<领域>.<名称>`（[IPC](docs/ipc.md#错误与翻译)）；迁移 SQL 发布后不改，结构变化只新增迁移（[数据](docs/data.md#数据库与迁移)）。
- 验证默认只跑与改动相关的定向测试和 `pnpm check`；全量测试只在维护者要求时运行。
- 每轮完成后按改动风险检查结构、import、格式与受影响行为，如实记录验证结果与限制，不以文件存在代替功能完成。
