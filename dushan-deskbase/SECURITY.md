# Dushan DeskBase 安全说明

[English](SECURITY.en.md)

Dushan DeskBase 是 `dushan-ai-native` 的桌面客户端（位于 `dushan-deskbase/`）。`v0.1.0` 已正式发布并受支持。完整的支持列表、披露规则与处理流程见仓库根目录的 [SECURITY.md](../SECURITY.md)。

## 报告与补充信息

- **请勿公开提 Issue**。请通过 `dushan-ai-native` 仓库 Security 页的私密漏洞报告提交（<https://github.com/dushanaicode/dushan-ai-native/security/advisories/new>，仓库公开并开启 Private vulnerability reporting 后可用），并在报告中注明涉及 `dushan-deskbase`。
- 建议补充：受影响的提交号或版本、Windows 版本、复现步骤或验证方法。
- 如需提供环境诊断，请仅附应用内“设置 → 关于 → 复制诊断信息”的脱敏文本；**切勿附上真实密钥、访问令牌、私钥、个人数据或本地数据库与日志原件**。

## 范围说明

- 覆盖 `dushan-deskbase/` 目录下的宿主（`src-tauri/`）、Rust 工作区 crates（`crates/`）、前端（`src/`）与构建/检查脚本（`scripts/`）。
- 第三方依赖（包括 `vendor/` 中随仓维护的上游组件）自身的漏洞，请优先报告给对应上游维护者；若直接影响 Dushan DeskBase，欢迎同步通过私密漏洞报告告知。
- 基于 Dushan DeskBase 派生的独立项目，请向对应项目的维护者报告。
