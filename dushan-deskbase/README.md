<p align="center">
  <img src="public/brand/logo.svg" width="88" alt="Dushan DeskBase 标志">
</p>

<h1 align="center">Dushan DeskBase</h1>

<p align="center"><a href="https://github.com/dushanaicode/dushan-ai-native">dushan-ai-native</a> 的桌面端 · Rust + Tauri 2 + React / TypeScript</p>

<p align="center">中文 | <a href="README.en.md">English</a></p>

DeskBase（产品名 `Dushan DeskBase`）是 [`dushan-ai-native`](https://github.com/dushanaicode/dushan-ai-native) 的桌面端，位于仓库的 `dushan-deskbase/` 目录。

每个人在自己电脑上安装 DeskBase，以会员身份登录到 ai-native 服务器使用。会员账号与服务端访问策略由 ai-native 后端管理；桌面端承担个人日常操作，同时提供本地设置、通知、托盘、本地文件、后台任务等桌面能力，并保留可选的本机所有者保护与应用锁。

> **当前进度**：第一版核心功能已经就绪，包括连接 ai-native 服务器（会员手机号登录）、个人中心（资料编辑、头像上传、短信改密与在线设备管理）、站内信、通知公告和后端模块插座（`deskbase-backend` + 按服务器登录状态过滤模块可见性）。代码按跨平台编写，仅电脑端能力已用条件依赖与编译门控隔开、移动端入口已就位。本版在 Windows 10 x64（19044）上完成了开发构建，10 个 WebView2 真实窗口场景全部复验通过。Windows 11 x64 是目标平台，尚未实测。本版未构建 Windows 安装包（NSIS）。macOS 和 Linux 仅做了静态适配，iOS 尚未验证。详见[平台支持](docs/native.md#平台)。不配置自动更新密钥（`src-tauri/release.json` 为 `null`）。

## 界面预览

登录 `dushan-ai-native` 后进入主界面，左侧按服务器登录状态列出可用模块，顶栏集成命令搜索（`Ctrl K`）、站内信入口、明暗切换与用户菜单。

![Dushan DeskBase 主界面](docs/images/main-zh.png)

首次启动或退出登录后，直接用会员手机号和密码或短信验证码登录。忘记密码时可通过短信设置新密码。下次登录会预填手机号。客户端不保存密码和短信验证码。

![会员登录](docs/images/connect-zh.png)

个人中心提供会员资料查看与修改、头像上传与清空、按服务端密码策略经短信验证码改密，以及在线设备查看与强制下线。

![个人中心](docs/images/profile-zh.png)

## 现有能力

DeskBase 内置 12 个模块。关闭 `server` 时，必须同时关闭依赖它的 6 个模块（`profile`、`inbox`、`announcement`、`customerservice`、`pay`、`trade`）。

- **会员登录与业务模块**
  - `server` 支持会员手机号登录和自动续期。刷新令牌存入系统凭据库。在“设置 → 会员账号”查看当前账号和只读服务器地址，或退出登录。
  - `profile`：个人中心，支持查看和修改会员资料、上传和清空头像、查看会员等级和积分明细、每日签到、按服务端密码策略通过短信验证改密、查看在线设备并强制下线其他设备、申请注销账号；
  - `inbox`：会员站内信，支持消息分页与筛选、查看详情、单条与全部已读、顶栏未读角标轮询以及新消息桌面通知；
  - `announcement`：会员通知公告，支持按标题搜索分页与公告详情查看，并演示按服务器登录状态（`requiresServerAuth`）过滤可见性。
  - `customerservice`：已登录会员通过顶栏“联系客服”发起咨询、留言和查看历史记录。
  - `pay` 提供收银台，可查看待付订单、提交支付、同步订单状态和关闭订单。
  - `trade` 提供商品浏览、下单和订单管理。
- **本机与开发模块**包括 `account`（本机所有者保护与应用锁）、`notify`（本机与桌面通知）、`files`（文件管理与预览）、`devtools`（任务与定时计划排查）、`demo`（样板与演示中心）。产品配置默认关闭后三项。
- **主题与外观**：标准主题（浅色与深色），支持强调色、紧凑密度与动效设置。
- **桌面能力**：设置中心、命令面板（Ctrl K）、托盘与关闭询问、开机自启（安装版）、全局快捷键、单实例、应用更新用的 HTTP 代理、本地数据库与缓存、备份恢复、脱敏诊断导出与中英文界面。

## 连接 ai-native 服务器

`docker/prepare.py` 为新部署生成的 Docker 配置默认放行以下两个 DeskBase 来源。手写后端配置时，请将对应平台的来源加入 `system.allowed_origins`，否则重启后无法恢复会话，访问令牌过期后也无法续期。

- **Windows**（及 Linux）：`http://tauri.localhost`
- **macOS、iOS**：`tauri://localhost`

默认关闭验证码。启用 `block_puzzle` 时，密码登录或发送短信会弹出滑块拼图。具体 YAML 配置项、反代要求与常见报错排查见[连接 ai-native 服务器](docs/server.md)。

## 开发与构建

打包前，在 [config.toml](config.toml) 的 `[server]` 下把 `url` 改成后端服务根地址，例如 `https://api.example.com`，不要加 `/app-api`。`server.url` 和模块开关随程序编译。改完要重新运行 `pnpm dev`，安装包也要重新构建。临时调试可以设置 `DESKBASE__SERVER__URL`，只在启动时覆盖地址。

要看演示和排查页，先在新的开发状态目录运行 `pnpm preset full`，再运行 `pnpm dev`，在“设置 → 高级”打开开发者模式。预设不会覆盖已有文件。没有发布更新渠道时，不显示更新和网络设置。HTTP 代理只用于应用更新，会员登录和业务请求直连后端。

以下命令在 `dushan-deskbase/` 目录下执行；PowerShell 请使用 `pnpm.cmd`。

### 环境要求

- Windows 10 / 11，带 WebView2 运行时
- Microsoft C++ 生成工具（Visual Studio Build Tools“使用 C++ 的桌面开发”），见 [Tauri 前置要求](https://v2.tauri.app/start/prerequisites/)
- Node.js 24 与 pnpm 11.16.0（`package.json` 固定版本）
- Rust stable 1.98 或更新版本

### 启动与验证

```powershell
pnpm.cmd install
pnpm.cmd check
pnpm.cmd build
```

本地启动开发窗口运行 `pnpm.cmd dev`（状态目录固定在 `Temp/dev-state`，不写用户目录；删掉该目录即可恢复初始状态）。

### 常用命令

| 命令 | 作用 |
|---|---|
| `pnpm dev` | 启动开发窗口（状态目录在 `Temp/dev-state`） |
| `pnpm check` | 运行全部检查：Rust 格式与 Clippy、TS 类型、分层与命名、IPC 合同、UI 套件、装配、展示目录、产品身份、发行配置、依赖许可、Biome |
| `pnpm test` | 运行单元测试；可指定子集（如 `pnpm test scripts`、`pnpm test web:src/app`），见 `pnpm test --help` |
| `pnpm build` | 构建可执行文件（不生成安装包） |
| `pnpm bundle` | 构建 Windows 安装包，见[构建 Windows 安装包](docs/release.md) |
| `pnpm generate` | 修改命令清单或合同类型后重新生成前端合同 |
| `pnpm preset` | 用 `minimal`、`tool`、`full` 预设创建开发配置 |
| `pnpm db` | 数据库工具：查看迁移状态、升级、导出 SQL，见[数据、任务与恢复](docs/data.md#数据库与迁移) |

## 扩展与模块

业务能力以独立模块形式接入，由宿主显式装配，模块之间不互相导入。

- 模块装配、权限声明、开关与裁剪方式见[模块与装配](docs/modules.md)。
- 要在 DeskBase 里接入自己的 ai-native 后端业务模块，直接参考[接入一个 ai-native 后端模块](docs/backend-module.md)（复用 `deskbase-backend` 与 `ModuleManifest.requiresServerAuth`，写操作与上传参考 `profile`，最小远端查询模块参考 `announcement`）。
- 要基于 DeskBase 改名并派生自己的独立桌面应用，见[派生指南](docs/derive.md)。

## 设计文档

| 文档 | 内容 |
|---|---|
| [连接 ai-native 服务器](docs/server.md) | 管理员配置来源放行（`system.allowed_origins`）、验证码限制与常见报错排查 |
| [接入后端模块](docs/backend-module.md) | 经 `deskbase-backend` 接入 ai-native 会员端业务模块的完整步骤 |
| [架构与分层规则](docs/architecture.md) | 定位、命名、目录结构、前后端依赖方向、检查一览 |
| [模块与装配](docs/modules.md) | 12 个内置模块、后端声明、前端清单与 `requiresServerAuth`、预设、模块裁剪 |
| [命令与 IPC](docs/ipc.md) | 唯一命令清单、准入与权限、流与任务、`backend.*.*` 错误码与接入约定 |
| [配置文件与设置](docs/settings.md) | 状态目录、配置来源与优先级、配置项、凭据库与设置页分节（含“会员账号”） |
| [数据、任务与恢复](docs/data.md) | 本地数据库与迁移、缓存、本机文件、任务、备份恢复、诊断包 |
| [原生能力与平台](docs/native.md) | 窗口与关闭、单实例、自启、全局快捷键、桌面通知、应用更新用的 HTTP 代理、平台支持 |
| [前端合同与扩展](docs/frontend.md) | 分层边界、kit、core、外壳、模块页面、演示中心、组合根 |
| [构建 Windows 安装包](docs/release.md) | 使用 `pnpm bundle` 构建 Windows 安装包 |
| [派生指南](docs/derive.md) | 改名、新增模块与移除模块的步骤参考 |

让 AI 编码代理参与 `dushan-deskbase/` 开发时，请先阅读 [AGENTS.md](AGENTS.md)。

## 参与、安全与许可

- 问题、建议与贡献统一走 [`dushan-ai-native`](https://github.com/dushanaicode/dushan-ai-native/issues)（请在标题注明 `deskbase`，报告问题时附 Windows 版本、复现步骤以及“设置 → 关于 → 复制诊断信息”中的脱敏文本）。
- 参与开发见[贡献指南](CONTRIBUTING.md)；安全漏洞请勿公开提 Issue，按[安全说明](SECURITY.md)私下报告。
- 许可随 `dushan-ai-native` 仓库；第三方依赖与随仓代码声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
