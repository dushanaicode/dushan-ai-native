# 变更记录（Changelog）

本文件记录 `dushan-ai-native` 的重要变更。格式遵循 [Keep a Changelog 1.1.0](https://keepachangelog.com/zh-CN/1.1.0/)，版本号计划遵循 [语义化版本 2.0.0](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.1.0] - 2026-12-24

首个公开版本。

### 后端（`dushan-backend/`）

- **AI 助手**：自建引擎 `framework/starter_ai` 与管理模块 `module_ai`。员工用对话查询和修改后台数据，写入前由本人确认。每个后台接口单独授权，可一键只读，有效权限为本人权限与 AI 授权的交集。支持 OpenAI 兼容的对话接口。Docker 部署默认带上，初始只读。
- **系统与基础设施**：组织、角色、菜单和数据权限，密码、短信、扫码和第三方登录，OAuth2，字典、消息、公告和日志，代码生成、文件、定时任务、消息队列与监控。
- **会员中心**：等级、经验、积分、签到、标签、分组、动态分群和自助注销。
- **支付**：微信扫码（APIv3）、支付宝电脑网站和开发用的模拟渠道，全额退款，支付通知重试。
- **CRM 与审批**：线索、客户、联系人、跟进和应收款，“标记已收”可以先送审。
- **IM 与客服**：员工单聊、会员客服的领取、分配、转接和接待历史。
- **商品与商城交易**：多规格商品、公开目录、下单、库存占用、发货、人工开通和退款。
- **数据库**：MySQL、PostgreSQL、TiDB、OceanBase、openGauss、KingbaseES 和达梦的建表脚本。

### 客户端

- **Web 管理端（`dushan-frontend/`）**：Vue 3 与 Element Plus，中英文界面，深浅两种主题。
- **DeskBase 桌面端（`dushan-deskbase/`）**：Rust、Tauri 2 与 React 19，支持会员登录、个人中心、站内信、联系客服、购买商品和收银台。
- **手机商城（`dushan-mall/`）**：uni-app，支持手机网页和微信小程序。
- **实时网关（`dushan-gateway/`）**：可选，用 Rust 推送 IM 实时通知。

### 部署与说明

- `docker/prepare.py` 为每次部署单独生成凭据，Docker Compose 一次启动数据库、缓存、后端和管理端。
- `AGENTS.md` 与 `docs/` 写明环境要求、启动、部署和检查方法，供开发者和 AI 编程助手使用。

### 已知限制

- 真实收款尚未用正式商户号验证。手机端只支持模拟付款，微信小程序未做真机测试。
- DeskBase 在 Windows 10 x64 上做过真实窗口测试，Windows 11 和安装包待验证，macOS 与 Linux 只做过静态检查。
- 访问令牌到期续期的瞬间，删除、改状态这类操作可能提示登录已失效，数据不会写入，重新操作一次即可。
