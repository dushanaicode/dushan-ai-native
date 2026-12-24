# 安全说明（Security Policy）

本文件适用于 `dushan-ai-native` 仓库（包括 `dushan-backend/`、`dushan-frontend/`、`dushan-deskbase/`、`dushan-mall/`、`dushan-gateway/` 与 `docker/`）。

## 受支持的版本

| 版本 | 状态 | 说明 |
| --- | --- | --- |
| `v0.1.0` | 已发布 | 受支持 |

## 私密报告漏洞

**请勿通过公开 Issue、Pull Request 或 Discussions 报告安全漏洞。**

请通过 GitHub 私密漏洞报告（Private Vulnerability Reporting）提交：

- 在 `dushan-ai-native` 仓库的 **Security** 页面点击 **Report a vulnerability**，或直接打开：<https://github.com/dushanaicode/dushan-ai-native/security/advisories/new>
- **可用前提**：上述入口在仓库公开并开启该功能（**Private vulnerability reporting**）后可用。

报告仅对报告者与仓库维护者可见。

### 报告建议包含的信息

- 受影响的模块（`dushan-backend`、`dushan-frontend`、`dushan-deskbase`、`dushan-mall`、`dushan-gateway` 或 `docker`）与提交号 / 版本；
- 漏洞现象、触发条件与潜在影响；
- 最小复现步骤或验证方法；
- 相关运行环境信息（例如操作系统、Python / Node.js / Rust 版本、数据库类型）。

**请勿提交敏感材料**：请勿在报告或附件中包含真实密钥、访问令牌、私钥、个人信息、内网地址，以及生产数据库或日志原件。涉及 `dushan-deskbase` 时，可附上应用内“设置 → 关于 → 复制诊断信息”生成的脱敏文本。

## 处理方式

- 维护者会在私密漏洞报告中与报告者核对细节并跟进修复。
- 确认属实的漏洞修复准备就绪后，再协调披露并在发布说明或安全公告中记录；如报告者愿意，可在说明中署名致谢。
- 当前未设定固定的公开响应时限承诺。

## 适用范围与排除项

- **在范围内**：本仓库单组织部署架构下的后端（`dushan-backend/`）、Web 管理端（`dushan-frontend/`）、桌面客户端（`dushan-deskbase/`）、手机商城（`dushan-mall/`）、实时网关（`dushan-gateway/`）及容器编排与初始化脚本（`docker/`）。AI 助手越过员工权限、数据范围或本人批准的情况也在范围内。
- **不在范围内**：
  - 自托管部署中的运维误配置（例如开放未鉴权内部端口、使用弱凭据、放宽跨域策略）；
  - 拒绝服务（DoS / DDoS）压力测试或社会工程学攻击；
  - 第三方依赖上游自身的已知漏洞（请优先向对应上游维护者报告；如直接影响本项目使用，欢迎通过私密渠道同步告知）；
  - 基于本项目派生的独立第三方仓库或定制发行版（请联系对应维护者）。
