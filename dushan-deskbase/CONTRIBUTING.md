# Dushan DeskBase 参与贡献

[English](CONTRIBUTING.en.md)

Dushan DeskBase 是 `dushan-ai-native` 的桌面客户端（位于 `dushan-deskbase/`）。通用的协作流程、行为准则、敏感材料禁令与贡献许可授权统一见仓库根目录的 [CONTRIBUTING.md](../CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md)；安全漏洞请勿提公开 Issue，请见 [SECURITY.md](SECURITY.md) 与根目录 [SECURITY.md](../SECURITY.md)。

本文件仅补充 `dushan-deskbase/` 特有的开发、检查与代码规则。

## 反馈补充

- 问题与建议请统一提交到 `dushan-ai-native` 仓库 Issue 表单，模块选择 `dushan-deskbase`。
- 报告缺陷时，请写明 Windows 版本与复现步骤，并可附上应用内“设置 → 关于 → 复制诊断信息”的文本（已脱敏，不含本机路径与账号；切勿贴入未脱敏日志或凭据）。

## 本地启动与常用命令

环境要求见 [README.md](README.md#开发与构建)（Windows 10 / 11 + WebView2、C++ 生成工具、Node.js `24.x`、`pnpm` `11.16.0`、Rust stable `>=1.98`）。在 `dushan-deskbase/` 目录下运行（PowerShell 请使用 `pnpm.cmd`）：

```powershell
pnpm.cmd install --frozen-lockfile
pnpm.cmd dev
```

`pnpm.cmd dev` 的本地状态目录固定在 `Temp/dev-state`，不写用户目录。

### 提交前检查与构建

```powershell
pnpm.cmd check
pnpm.cmd test
```

- `pnpm check`：运行 Rust 格式与 Clippy、TypeScript 类型、分层与命名、IPC 合同、UI 套件、装配、展示目录、产品身份、发行配置、依赖许可与 Biome 检查。
- `pnpm test`：运行 Rust、前端与脚本单元测试；局部验证可跑定向子集（如 `pnpm test scripts`、`pnpm test web:src/modules/notify`、`pnpm test rust:ipc_tests`），提 PR 前再完整运行。
- 格式修复：`cargo fmt --all` 与 `pnpm exec biome check --write .`。
- 其他常用命令：`pnpm generate`（修改命令清单或合同类型后重新生成前端合同）、`pnpm build`（构建可执行文件）、`pnpm bundle`（构建 Windows 安装包，见 [docs/release.md](docs/release.md)）。
- 仓库根目录的 CI 会在涉及 `dushan-deskbase/` 变更时执行 `pnpm run check` 与 `pnpm run test`；提交前请先在本地全部通过。

## 提交范围与代码规则

- 提交信息遵循根目录约定式提交格式，范围统一写 `deskbase`（例如 `feat(deskbase): 补充服务器连接状态提示`），仅署作者本人，不加 AI 署名。
- 完整架构与工程约束见 [AGENTS.md](AGENTS.md) 与 [docs/](docs/)，最常涉及：
  - 前端依赖单向：`lib → kit → core → visual / shell / modules → app`，模块之间不互相导入（见 [docs/architecture.md](docs/architecture.md)）。
  - Rust 侧仅宿主 `src-tauri` 依赖 Tauri，模块之间不互相导入。
  - 新依赖须为宽松许可且发布满 14 天，引入前先在 Issue 说明用途；npm 直接依赖写精确版本。
  - 凭据、运行数据与私钥不得进入源码、提交或日志。

## 贡献的授权

提交即表示你同意以 [MIT 许可证](../LICENSE) 提供你的贡献。详见[仓库贡献指南](../CONTRIBUTING.md#贡献的授权)。提 PR 时须在 PR 模板中勾选确认贡献许可条款。
