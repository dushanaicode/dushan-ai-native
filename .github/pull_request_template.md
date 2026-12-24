> **提交前须知**
> - **不要粘贴敏感材料**：请勿在 PR 描述、提交内容、日志或截图中包含真实密钥、访问令牌、私钥、个人信息、内网地址或生产数据。
> - **安全漏洞请走私密报告**：安全问题请勿通过公开 PR 或 Issue 披露，请查看仓库根目录 `SECURITY.md` 并通过 GitHub Security 页的私密漏洞报告提交（仓库公开并开启该功能后可用）。

## 变更摘要

<!-- 简要说明本次改了什么、为什么这样改。 -->

- 关联 Issue：`Fixes #` / `Refs #`（无则写无）

## 改动范围

- [ ] `dushan-backend`（后端服务与框架）
- [ ] `dushan-frontend`（Web 管理端）
- [ ] `dushan-deskbase`（桌面客户端）
- [ ] `docker`（部署与初始化）
- [ ] `dushan-test`（测试）
- [ ] 文档 / 项目治理

## 本地验证

<!-- 列出你在本地实际执行的命令与结果摘要（勿贴敏感信息或未脱敏日志）。 -->

- [ ] 后端：`ruff check .`、`ruff format --check .` 与相关 `pytest`
- [ ] Web 管理端：`pnpm run check` 与 `pnpm run build:ele`
- [ ] DeskBase：`pnpm run check` 与 `pnpm run test`
- [ ] 仅文档 / 配置改动，已完成对应格式与链接核对

## 贡献来源

- [ ] 仅人工编写
- [ ] 包含 AI 辅助（本人已理解全部改动并完成本地实测，未粘贴私有对话记录）

## 贡献许可确认（必选）

- [ ] 我同意以 MIT 许可证提供本次贡献。
- [ ] 我确认本 PR 不包含密钥、令牌、私钥、个人信息、内网地址或生产数据，且不涉及未公开披露的安全漏洞。
- [ ] 我已阅读并遵守仓库根目录的 `CONTRIBUTING.md` 与 `CODE_OF_CONDUCT.md`。
