<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/banner-dark.webp">
    <img src="docs/images/readme/banner-light.webp" width="100%" alt="DuShan AI Native：对话，Agent 在后台把事办了。画面里有 Web 管理端、AI 助手和 DeskBase 桌面端">
  </picture>
</p>

# DuShan AI Native 企业级全栈开发平台

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Rust-1.98+-B7410E?logo=rust&logoColor=white" alt="Rust">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/FastAPI-0.137-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Tauri-2.x-24C8DB?logo=tauri&logoColor=white" alt="Tauri">
  <img src="https://img.shields.io/badge/Vue-3.x-4FC08D?logo=vuedotjs&logoColor=white" alt="Vue3">
  <img src="https://img.shields.io/badge/Vben--Admin-5.x-2F80ED?logo=vite&logoColor=white" alt="Vben Admin">
  <img src="https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white" alt="MySQL">
  <img src="https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white" alt="Redis">
  <img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License">
</p>

<p align="center">
  <strong>Python + Rust 混合语言架构，为 AI 时代超级个体 / 企业 AI 落地 打造的全栈企业级 AI-Native 开发平台。</strong>
</p>

<p align="center">
  <b>中文</b> · <a href="README.en.md">English</a> · <a href="#技术选型与架构决策">技术选型</a> · <a href="#-界面预览">界面预览</a> · <a href="#-快速开始">快速开始</a> · <a href="#-给-agent-看的">给 Agent 看的</a>
</p>

> **严肃声明：现在、未来都不会有商业版本，所有代码全部开源！！**

## 📖 写在前面的话

一门语言，对应着一个生态。

以前做系统，习惯用一门语言包办所有事，因为很难找齐会每门语言的人。AI 时代反过来了：写哪门语言不再是门槛，**选对生态才是**。所以混合语言架构反而更吃香：让不同的语言、不同的生态，各自去做最擅长的事，再配合起来。

**Python 和 Rust，可以说是天作之合。** Python 有最完整的 AI 生态，写业务最快；Rust 性能极致、没有 GC，扛得住连接和计算。本项目就按这个思路搭建，旨在 AI 时代为开发者提供开箱即用的企业级全栈 AI 开发平台。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/architecture-dark.svg">
  <img src="docs/images/readme/architecture-light.svg" width="100%" alt="混合语言架构：TypeScript 做界面，Rust 负责连接和性能，Python 写业务和 AI。底层的 HTTP 服务器、数据校验和密码加密也由 Rust 完成。图上标有更新日期">
</picture>

## 技术选型与架构决策

### 1. 为什么选择 Python + Rust 混合架构？

业务和性能，对语言的要求不一样，我们分开选。

**业务选 Python。** 大模型的 SDK 和 Agent 框架大多先支持 Python，写起来也快。我们实测过，让 AI 加一个“设备借用”模块，**14 分钟**就能用。

**性能选 Rust。** 它没有垃圾回收，内存占用低，适合长连接和大量计算。比如数据校验库 Pydantic，内核换成 Rust 后，常见场景比旧版快**约 17 倍**（[官方测试](https://pydantic.dev/articles/pydantic-v2)）。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-languages-dark.svg">
  <img src="docs/images/readme/tech-languages-light.svg" width="100%" alt="四门语言对比。业务方面，Python 的 AI 生态最全、开发最快、擅长复杂业务；性能方面，Rust 的并发与计算能力最强">
</picture>

Java 和 Go 的 AI 生态跟得慢，全用 Rust 写业务又太费时间，所以没有只选一门语言。

**写后台业务，只用 Python。** Rust 的部分已经封装好，不懂 Rust 也能开发。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-iceberg-dark.svg">
  <img src="docs/images/readme/tech-iceberg-light.svg" width="100%" alt="水面以上是平时写的 Python：接口、业务、AI 助手。水面以下是底层运行的 Rust：Granian、Pydantic、bcrypt、nh3，以及自研的长连接网关和桌面端内核">
</picture>

### 2. 为什么选择 FastAPI？

做 AI 后台，每天都要用到流式输出、数据校验和接口文档。这三样 FastAPI 都自带，Django 和 Flask 要自己配，或者另外装库。

| | FastAPI | Django | Flask |
| :--- | :--- | :--- | :--- |
| 流式输出（AI 边生成边显示） | **自带** | 支持有限 | 支持有限 |
| 数据校验 | **自带** | 以表单为主 | 另外装 |
| 接口文档 | **自动生成** | 另外装 | 另外装 |
| 按需选用组件 | **可以** | 整套使用 | 可以 |

### 3. 为什么把 AI 做进后台，而不是外接 MCP？

外接 MCP，要多开发、多部署一个服务，还要多管一套账号和密钥。AI 做进后台，直接调用现有接口，权限和操作日志也是现成的。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-ai-path-dark.svg">
  <img src="docs/images/readme/tech-ai-path-light.svg" width="100%" alt="外接 MCP：员工、AI 工具、MCP 服务，再到后台的接口和数据。AI 做进后台：员工直接找后台里的 AI 助手，由它调用接口和数据">
</picture>

企业用 AI，最担心越权和改错数据。我们是这样做的：

<table>
  <tr>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-permission-dark.svg"><img src="docs/images/readme/tech-permission-light.svg" width="240" alt="本人的权限和开放给 AI 的接口，重叠的部分才是 AI 能用的"></picture></p>
      <b>权限和本人一致</b><br>员工看不到的数据，AI 也看不到。
    </td>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-approval-dark.svg"><img src="docs/images/readme/tech-approval-light.svg" width="240" alt="改动示例：渡山的部门从采购部改为技术部，可以拒绝或批准"></picture></p>
      <b>改数据要本人批准</b><br>先列出改谁、从什么改成什么，批准后才写入。
    </td>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-search-dark.svg"><img src="docs/images/readme/tech-search-light.svg" width="240" alt="530 个接口里，一次最多取 5 个"></picture></p>
      <b>接口按需查找</b><br>530 个接口，一次最多给模型 5 个，省 Token，也不容易选错。
    </td>
  </tr>
</table>

三种方式不冲突：查业务、改业务用后台里的 AI，接第三方工具用 MCP，写文档、做表格用通用 AI 助手。

<details>
<summary>完整对比表</summary>

在启动本项目时，我们针对后端语言与 Web 框架进行了多维度的评估与对比，并做出了明确的选择。

**1. Python + Rust 混合架构**

| 对比维度 | Python (业务与 AI) | Java (传统企业级) | Go (高并发敏捷) | Rust (极致性能) | 混合决策与考量 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AI/Agent 生态** | **绝对优势**<br>首发生态，最完备的 RAG 与智能体框架 | **较弱**<br>LLM 与智能体原生生态相对滞后，应用层多依靠桥接或二次封装 | **较慢**<br>底层接入和算子生态非常有限 | **起步中**<br>性能优异，但应用层库的生态深度不足 | **Python 首选**：AI 时代后台必须原生对接大模型，Python 拥有第一手生态。 |
| **超级个体开发效率** | **极高**<br>动态语言，代码量极少，配合 AI 辅助开发极其迅速 | **中等**<br>面向大团队和工程严谨性设计，开发链条与样板代码较重 | **较高**<br>语法简单，但表达力偏弱，样板代码多 | **较低**<br>编译严苛，心智负担重，前期迭代速度慢 | **Python 首选**：超级个体需要一天甚至数小时落地新功能。环境装好后，我们实测让 AI 加一个“设备借用”模块，14 分钟用上。 |
| **高并发与底层性能** | **中等**<br>受限于 GIL 锁，依靠异步协程支持高吞吐，纯计算能力弱 | **优秀**<br>多线程并发极强，垃圾回收调优成熟 | **极优**<br>天然支持高并发，Goroutine 轻量 | **极致**<br>无 GC，零成本抽象，性能比肩 C++ | **Rust 补强**：普通接口由 FastAPI 协程处理，长连接和桌面端内核已经交给 Rust，设备接入与核心计算继续下沉。 |
| **复杂业务领域建模** | **优秀**<br>语法简洁表达力强，配合 Pydantic 轻松定义复杂 DTO 结构 | **优秀**<br>传统的 OOP 强类型建模，生态极成熟 | **一般**<br>缺乏传统高级面向对象特性，复杂业务建模较为别扭 | **较难**<br>所有权和生命周期限制，复杂业务结构定义心智负担重 | **Python 承载业务**：利用 Pydantic 强大的数据校验与 SQLAlchemy 异步 ORM 结合，优雅进行复杂业务领域建模。 |

> **💡 架构选型结论：**<br>
> 为什么不选 Go/Java？因为它们失去了 **AI 生态的首发主动权**。为什么不单选 Rust？因为**全功能业务开发需要极致的速度**。<br>
> 我们最终决定采用 **Python 为骨架（承载 AI 助手和全部通用业务） + Rust 为内核（承载长连接、桌面端与性能瓶颈）** 的混合架构，界面交给 TypeScript。<br>
> **只维护这一个版本**，吃性能的部分会继续换成 Rust 内核。

**天作之合不是口号。** Python 生态自己就在用 Rust 换内核，本项目每天都在跑：

| 平时写的是 Python | 底下跑的是 Rust |
| :--- | :--- |
| FastAPI 接口 | [Granian](https://github.com/emmett-framework/granian)：Rust 写的 HTTP 服务器，本项目的默认引擎 |
| 数据校验 | [Pydantic v2](https://pydantic.dev/articles/pydantic-v2)：内核用 Rust 重写，官方基准比 v1 快 4～50 倍 |
| 密码加密 | [bcrypt](https://github.com/pyca/bcrypt) |
| 内容清洗与代码检查 | [nh3](https://github.com/messense/nh3)、[Ruff](https://github.com/astral-sh/ruff) |

---

**2. FastAPI、Django 与 Flask**

在 Python Web 框架中，我们对比了主流的三大框架：

| 评估维度 | FastAPI (0.137 本项目选择) | Django (6.0+ 经典全家桶) | Flask (3.1+ 轻量级微框架) | 决策支撑理由 |
| :--- | :--- | :--- | :--- | :--- |
| **异步高并发支持 (ASGI)** | **👑 原生异步**<br>基于 Starlette，天生支持 `async/await` 高并发 | **渐进支持**<br>Django 6.x 虽已具备异步 ORM API（如 aget），但受限于同步数据库驱动、中间件线程池回退，以及庞大同步生态，难以实现全链路 100% 协程化 | **同步为主**<br>基于经典 WSGI 架构，仅能支持 async 视图的外挂适配，在高并发长连接与 SSE 流式响应场景下开销仍较大 | FastAPI 原生支持异步，能以极低的资源消耗承载大模型的流式回答与高并发 API 请求。 |
| **数据校验与强类型** | **👑 Pydantic v2 原生集成**<br>全流程强类型约束，极其安全高效 | **内置校验较重**<br>基于经典表单与 ORM 体系设计，在纯 API 的 JSON 强校验场景下开发效率稍低 | **缺乏内置强校验**<br>无内置的数据校验层，通常需手动引入第三方扩展库进行治理 | Pydantic v2 的内核由 Rust 编写，又快又严，是构建企业级 DTO 强校验规范的最佳利器，也是“Python + Rust”最好的例子。 |
| **接口文档自动生成** | **👑 自动生成**<br>开箱即用 Swagger UI 与 ReDoc，支持零配置接口联调 | **需额外配置**<br>无内置 OpenAPI 自动生成，通常需要引入第三方库（如 drf-yasg/drf-spectacular）进行补充 | **无内置生成**<br>需要依赖第三方扩展包，或通过人工方式编写与维护 Swagger/API 文档 | 自动生成的 Swagger UI 使得前后端协同效率极大提升，超级个体开发不再需要手写接口文档。 |
| **框架复杂度与控制力** | **⚖️ 适中**<br>只做 Web 与校验核心，ORM、任务调度可任意插拔，适合模块化解耦 | **全家桶设计**<br>高度集成 ORM、模板引擎、Admin 平台，适合传统单体系统，对解耦架构略显偏重 | **极简灵活**<br>仅保留核心路由和 Context，无企业级架构约束，在大型复杂项目中的规范治理成本较高 | FastAPI 的模块设计自由度极高，方便我们将 `framework/` 抽离，并独立封装 21 个 `starter` 组件。 |

---

**3. 原生 AI、外接 MCP 与通用 AI 助手**

给后台加 AI，常见的办法是外接一层 MCP，或者直接用通用 AI 助手。我们也做了对比：

| 评估维度 | 原生 AI (本项目选择) | 外接一层 MCP (常见做法) | 通用 AI 助手 (桌面智能体) | 决策支撑理由 |
| :--- | :--- | :--- | :--- | :--- |
| **调用链路** | **👑 直达接口**<br>AI 和业务在同一个后端，直接调用 | **多一层**<br>AI 工具 → MCP 服务 → 后台接口，多一个服务要写、要部署 | **先接系统**<br>先做好连接，才看得到业务数据 | 少一层，就少一份代码、一套密钥、一处故障。 |
| **权限** | **👑 就是你本人**<br>本人权限 ∩ 开放给 AI 的接口，数据范围照样生效 | **另外对接**<br>常见做法是共用一个大权限的服务账号 | **看怎么接**<br>取决于连接时给了什么账号 | 员工让 AI 办事，不会超出自己的权限，日志也记在本人名下。 |
| **改数据** | **👑 先批准再写入**<br>列出改谁、从什么改成什么，批准后只执行一次 | **看客户端**<br>确认框里常常是一段参数 | **看产品**<br>各家做法不同 | 业务数据改错一次代价很大，必须由本人点头。 |
| **工具数量** | **👑 用到再找**<br>530 个接口都已登记，按需搜索，一次最多给模型 5 个 | **容易塞满**<br>接口说明一次全给模型，又慢又贵，还容易选错 | **看插件**<br>装得越多，越要自己取舍 | 接口再多，模型看到的始终只有几个。 |
| **擅长的事** | **办业务**<br>查数据、改数据 | **接第三方工具**<br>一个协议接很多家 | **👑 写文档、做表格** | 三者不冲突：办公交给通用助手，业务交给后台里的 AI。 |

<sub>权限和工具数量这两点，OWASP 的 [MCP 安全清单](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html)和 MCP 官方的[客户端建议](https://modelcontextprotocol.io/docs/develop/clients/client-best-practices)也有提醒。</sub>

</details>

---

## 🎯 我为什么做这个项目

以前我们学编程，很多时候是从语法、框架、八股开始学。

但真正能让一个人进步的，是你能不能把一个系统跑起来，能不能理解它的业务，能不能改它，能不能部署它，最后能不能用它解决自己的实际问题。

所以我希望 **`DuShan AI Native`** 不只是一个普通的开源代码仓库，而是一个长期公开构建的样板：

- **混合语言架构**：怎么让 Python、Rust、TypeScript 各做各擅长的事，再配合成一个系统。
- **企业级后台标准**：怎么用 Python / FastAPI 做出稳定、标准、带有权限和审计的企业级后台。
- **企业级业务生态**：怎么在 Python 生态中构建一套覆盖全面、逻辑严密的完整企业级业务架构体系。
- **AI-Native 后台**：怎么让 AI 真正进入后台系统，而不仅仅只是充当一个独立的聊天对话框。
- **AI-First 协作模式**：怎么利用 Agent、MCP、Skills 辅助自己日常的开发、审查和知识管理。
- **超级个体支撑**：怎么让一个普通开发者，逐步变成能够借助 AI 独立做产品的超级个体（One-Person Company）。

> [!NOTE]
> **关于公开构建规范**：每个模块进来之前，都要先写清规格，再过审查、测试和真实浏览器走查。该删的删，该重写的重写，不为了快而牺牲长期可维护性。

---

## 阶段划分与公开构建路线

DuShan 遵循 **“先基座层、再智能化层、再业务应用层”** 的核心优先级进行公开构建：

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 12, "rankSpacing": 20, "padding": 10}}}%%
graph LR
    A["✅ 1 通用基座"] --> B["✅ 2 AI 原生"]
    B --> C["✅ 3 会员支付"]
    C --> D["✅ 4 实时触达"]
    D --> E["✅ 5 核心业务"]
    E --> F["⏳ 6 官网独立站"]
    F --> G["⏳ 7 进销存"]
    G --> H["⏳ 8 物联网"]
```

| 阶段 | 核心模块 | 构建目标与定位 | 开发优先级 | 当前状态 |
| :--- | :--- | :--- | :---: | :--- |
| **0** | 仓库整理、README、Docker | 让公开仓库能被理解、配置并快速启动。 | 基础前置 | ✅ 已完成 |
| **1** | `framework`、`system`、`infra` | **通用的后台基座层**：为后续系统打下稳定性基础。 | 基础前置 | ✅ 已完成 |
| **2** | `ai` | **AI 智能化层**：员工用对话查数据、改数据，建立 AI 主线。 | 核心主线 | ✅ 一期完成<br>⏳ AI 客服、知识库、问数 |
| **3** | `member`、`pay` | **用户与交易基础层**：为后续商城与 AI 计费提供能力。 | 交易配套 | ✅ 一期完成<br>⏳ 商户验证、订阅计费 |
| **4** | `im`、`dushan-gateway` | **触达层**：实时单聊与在线客服，Rust 网关接管长连接。 | 触达配套 | ✅ 一期完成<br>⏳ 公众号 |
| **5** | `product`、`trade`、`crm` | **业务应用层**：商城、客户与审批，全面展示真实业务复杂度。 | 业务扩展 | ✅ 一期完成<br>⏳ 购物车、优惠券 |
| **6** | `cms`、独立站 | **对外网站层**：不开商城是企业官网，开了就是独立站。AI 写内容、翻译、接待访客。 | 对外经营 | ⏳ 规划中 |
| **7** | `erp` | **企业经营层**：轻量进销存，把采购、库存和发货连起来。 | 行业深化 | ⏳ 规划中 |
| **8** | `iot`、网关层 | **设备与网关层**：物理设备接入、规则引擎和多端协同能力扩展，由 Rust 承载。 | 物理扩展 | ⏳ 规划中 |

---

## 💡 核心功能矩阵

我们使用简洁的图标标记功能的技术特性属性：**AI 智能特征** (🤖) · **FastAPI 异步加持** (⚡) · **Rust 承载** (🦀) · **标准底座能力** (📦)。✅ 已可用，⏳ 规划中。

### 1. 通用基座 (System & Infra)

| 模块 | 子功能 | 特性标识 | 状态 |
| :--- | :--- | :---: | :---: |
| **System** | 用户、角色、菜单、部门、岗位、字典、地区、通知公告、站内信、操作日志 | 📦 | ✅ |
| **Auth** | 多终端登录（密码、短信、扫码、第三方）、Token 管理、OAuth2、RBAC 权限、数据权限 | ⚡ | ✅ |
| **Infra** | 代码生成器、文件存储、定时任务、消息队列、配置管理、访问与错误日志、服务器与 Redis 监控 | 📦 | ✅ |

### 2. AI 原生能力 (AI & Agent)

| 模块 | 子功能 | 特性标识 | 状态 |
| :--- | :--- | :---: | :---: |
| **Assistant** | 对话查数据、改数据，流式回答，会话记录 | 🤖 ⚡ | ✅ |
| **Agent** | 按需搜索工具、逐个接口授权、一键只读、人工干预确认 (HITL) | 🤖 ⚡ | ✅ |
| **Model** | 多个供应商与模型、密钥加密保存、Token 用量记录 | 🤖 | ✅ |
| **Knowledge & RAG** | 多格式文档解析、混合检索、引文追踪、权限隔离知识库 | 🤖 | ⏳ |
| **MCP** | 工具映射：给外部 AI 工具开一个受控入口，沿用员工本人的权限 | 🤖 | ⏳ |
| **Workflow** | AI 智能工作流流转、审批链路自动匹配、任务自动化执行 | 🤖 | ⏳ |

### 3. 业务与扩展模块 (Business Ecosystem)

| 模块 | 子功能 | 特性标识 | 状态 |
| :--- | :--- | :---: | :---: |
| **Member** | 等级、经验、积分、签到、标签、分组、动态分群、收件地址、自助注销 | 📦 | ✅ |
| **Pay** | 微信扫码、支付宝电脑网站、查单关单、全额退款、重复回调只入账一次 | ⚡ | ✅<br>待商户验证 |
| **IM** | 员工单聊；会员咨询、自动分配、转接，换了客服也能看到之前的对话 | ⚡ 🦀 | ✅ |
| **CRM & BPM** | 线索、客户、联系人、跟进、应收款，“标记已收”可以先送审 | 📦 | ✅ |
| **Mall** | 多规格商品、下单占库存、快递或人工开通、自动收货、退款审核 | 📦 | ✅ |
| **客户端** | Web 管理端给员工用，DeskBase 桌面端和手机商城给会员用 | 🦀 | ✅<br>小程序待验证 |
| **Website (CMS)** | 企业官网与独立站：页面、文章、多语言、搜索收录，访客留言变成线索 | 🤖 📦 | ⏳ |
| **Enterprise** | 轻量进销存 (ERP)、设备接入 (IoT)、公众号 (MP) | 📦 🦀 | ⏳ |

---

## 👀 界面预览

<img src="docs/images/readme/ai-demo.webp" width="100%" alt="真实界面录屏：先问还有哪些应收款没收，AI 助手查完直接回答；再让它把渡山调到技术部，它列出从采购部改到技术部，本人批准后才写入">

<table>
  <tr>
    <td width="50%" align="center"><a href="docs/images/readme/home.webp"><img src="docs/images/readme/home.webp" alt="管理端首页：上面是 AI 输入框，下面是待处理事项"></a><br>首页：上面问 AI，下面是待办</td>
    <td width="50%" align="center"><a href="docs/images/readme/ai-grants.webp"><img src="docs/images/readme/ai-grants.webp" alt="逐个接口设置 AI 能不能用"></a><br>哪些接口给 AI 用，你说了算</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/service.webp"><img src="docs/images/readme/service.webp" alt="客服工作台：待接待的会员、正在进行的对话"></a><br>客服工作台</td>
    <td align="center"><a href="docs/images/readme/codegen.webp"><img src="docs/images/readme/codegen.webp" alt="代码预览：从 office_asset_borrow 表生成 14 个文件"></a><br>一张表，生成 14 个文件</td>
  </tr>
</table>

<img src="docs/images/readme/three-ends.webp" width="100%" alt="同一笔订单的咨询：客服在 Web 管理端回复，会员在 DeskBase 桌面端看到，手机上显示已发货">

<details>
<summary>更多界面</summary>

<table>
  <tr>
    <td width="33%" align="center"><a href="docs/images/readme/ai-crm.webp"><img src="docs/images/readme/ai-crm.webp" alt="AI 助手回答青屿建筑设计的跟进情况和欠款"></a><br>问客户进展</td>
    <td width="33%" align="center"><a href="docs/images/readme/ai-approve.webp"><img src="docs/images/readme/ai-approve.webp" alt="批准框列出客户、跟进内容和下次跟进日期"></a><br>批准 AI 的改动</td>
    <td width="33%" align="center"><a href="docs/images/readme/ai-ops.webp"><img src="docs/images/readme/ai-ops.webp" alt="AI 助手回答今天谁改过员工资料，列出操作人、时间和改动内容"></a><br>问日志</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/crm.webp"><img src="docs/images/readme/crm.webp" alt="客户详情与跟进记录"></a><br>客户跟进</td>
    <td align="center"><a href="docs/images/readme/approval.webp"><img src="docs/images/readme/approval.webp" alt="应收款审批详情"></a><br>审批</td>
    <td align="center"><a href="docs/images/readme/operlog.webp"><img src="docs/images/readme/operlog.webp" alt="操作日志：改动内容和操作人"></a><br>操作日志</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/users.webp"><img src="docs/images/readme/users.webp" alt="用户与部门"></a><br>用户与部门</td>
    <td align="center"><a href="docs/images/readme/role.webp"><img src="docs/images/readme/role.webp" alt="为角色分配菜单权限"></a><br>角色权限</td>
    <td align="center"><a href="docs/images/readme/jobs.webp"><img src="docs/images/readme/jobs.webp" alt="定时任务列表"></a><br>定时任务</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/files.webp"><img src="docs/images/readme/files.webp" alt="文件空间"></a><br>文件</td>
    <td align="center"><a href="docs/images/readme/redis.webp"><img src="docs/images/readme/redis.webp" alt="Redis 监控"></a><br>Redis 监控</td>
    <td align="center"><a href="docs/images/readme/member.webp"><img src="docs/images/readme/member.webp" alt="会员详情"></a><br>会员详情</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/orders.webp"><img src="docs/images/readme/orders.webp" alt="支付订单"></a><br>支付订单</td>
    <td align="center"><a href="docs/images/readme/product.webp"><img src="docs/images/readme/product.webp" alt="编辑多规格商品"></a><br>多规格商品</td>
    <td align="center"><a href="docs/images/readme/newmodule.webp"><img src="docs/images/readme/newmodule.webp" alt="新做的设备借用页面，右侧 AI 助手回答谁借了设备超期还没还"></a><br>14 分钟做出的新模块</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/desk-home.webp"><img src="docs/images/readme/desk-home.webp" alt="桌面端首页"></a><br>桌面端首页</td>
    <td align="center"><a href="docs/images/readme/desk-service.webp"><img src="docs/images/readme/desk-service.webp" alt="会员在桌面端向客服提问"></a><br>桌面端：联系客服</td>
    <td align="center"><a href="docs/images/readme/desk-inbox.webp"><img src="docs/images/readme/desk-inbox.webp" alt="桌面端站内信"></a><br>桌面端：站内信</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/mall-home.webp"><img src="docs/images/readme/mall-home.webp" alt="手机：挑商品"></a><br>手机：挑商品</td>
    <td align="center"><a href="docs/images/readme/mall-detail.webp"><img src="docs/images/readme/mall-detail.webp" alt="手机：选规格"></a><br>手机：选规格</td>
    <td align="center"><a href="docs/images/readme/mall-order.webp"><img src="docs/images/readme/mall-order.webp" alt="手机：看物流"></a><br>手机：看物流</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/light.webp"><img src="docs/images/readme/light.webp" alt="浅色主题"></a><br>浅色主题</td>
    <td align="center"><a href="docs/images/readme/english.webp"><img src="docs/images/readme/english.webp" alt="英文界面"></a><br>英文界面</td>
    <td></td>
  </tr>
</table>

</details>

---

## 🚀 快速开始

**先问问你的 Agent 合不合适**，把这句话发给它：

```text
读一下 https://github.com/dushanaicode/dushan-ai-native ，告诉我它适不适合我的项目，能省掉哪些活，还缺什么。
```

**让 AI 帮你装**：

```text
克隆 https://github.com/dushanaicode/dushan-ai-native ，照 docs/getting-started.md 用 Docker 跑起来。
缺什么先告诉我，遇到端口冲突或已有数据就停下。完成后给我访问地址和初始账号文件的位置，不要输出密码。
```

**自己装**，四条命令：

```bash
git clone https://github.com/dushanaicode/dushan-ai-native && cd dushan-ai-native
python -m pip install bcrypt PyYAML
python docker/prepare.py --origin http://localhost:18080
docker compose -f docker/app/compose.yaml up -d --build
```

打开 <http://localhost:18080>，初始账号在 `Temp/docker-runtime/credentials.json`。

<sub>需要 Docker 和 Python 3.12。Ubuntu、WSL 第二行换成 `sudo apt install -y python3-bcrypt python3-yaml`，第三行用 `python3`。</sub>

**加一个自己的业务**：

```text
照 AGENTS.md 的“新建业务模块”，帮我加一个“办公设备借用”。
先列出表、接口、权限和文件清单，我确认后再写代码和测试。
```

[环境要求](docs/environment.md) · [如何启动](docs/getting-started.md) · [打开 AI 助手](docs/getting-started.md#让-ai-助手开口说话) · [如何部署](docs/deployment.md) · 国内用 [Gitee 镜像](https://gitee.com/dushan-ai/dushan-ai-native)

---

## 🛠️ 技术栈与学习路径

我们采用主流、高效的现代 Python + Rust + TypeScript 全栈技术链条。下方提供了我们在项目中落地这些技术的参考依据和官方推荐学习路径：

| 方向 | 选用技术 | 对应版本 | 学习路径与官方文档参考 |
| :--- | :--- | :--- | :--- |
| **后端框架** | FastAPI | `0.137` | [FastAPI 官方文档](https://fastapi.tiangolo.com/zh/) |
| **异步 ORM** | SQLAlchemy | `2.0` | [SQLAlchemy 2.0 异步用法](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html) |
| **数据校验** | Pydantic（Rust 内核） | `v2 (2.13)` | [Pydantic v2 官方文档](https://docs.pydantic.dev/latest/) |
| **HTTP 服务器** | Granian（Rust） | `2.7` | [Granian 说明](https://github.com/emmett-framework/granian) |
| **实时网关** | Axum（Rust） | `0.8` | [Axum 官方文档](https://docs.rs/axum/latest/axum/) |
| **桌面端** | Tauri（Rust）+ React | `2.x` / `19` | [Tauri 2 官方中文文档](https://v2.tauri.app/zh-cn/) |
| **前端框架** | Vue 3 | `3.5` | [Vue3 官方中文文档](https://cn.vuejs.org/) |
| **前端基座** | Vben Admin + Element Plus | `5.7` / `2.14` | [Vben Admin 官方文档](https://doc.vben.pro/) |
| **手机端** | uni-app | `Vue 3` | [uni-app 官方文档](https://uniapp.dcloud.net.cn/) |
| **数据库** | MySQL（默认） | `8.4` | 另有 PostgreSQL、TiDB、OceanBase、openGauss、KingbaseES、达梦的[建表脚本](dushan-backend/sql/) |
| **缓存与队列** | Redis（可换 RabbitMQ、Kafka） | `7.x / 8.x` | [Redis 官方开发指南](https://redis.io/docs/latest/) |

---

## 🗂️ 仓库结构定义

```text
dushan-ai-native/
├── dushan-backend/     # Python       FastAPI 后端：框架组件、业务模块、AI 助手
├── dushan-gateway/     # Rust         实时网关，可选
├── dushan-deskbase/    # Rust + TS    会员桌面端（Tauri 2 + React）
├── dushan-frontend/    # TypeScript   Web 管理端（Vue 3 + Vben Admin）
├── dushan-mall/        # TypeScript   手机商城（uni-app：手机网页、微信小程序）
├── dushan-test/        # 契约测试和自动化测试
├── docker/             # 部署与初始化
├── docs/               # 环境要求、如何启动、如何部署
└── AGENTS.md           # 给 AI 编程助手的安装、开发和检查说明
```

---

## 🧭 给 Agent 看的

人可以跳过。Agent 读完这段，就能判断它适不适合你的项目。

<details>
<summary>项目事实、适合谁、限制、代码在哪</summary>

```yaml
name: DuShan AI Native
version: 0.1.0
license: MIT    # 代码、文档、SQL 全部公开，没有闭源商业版
what: 开箱即用的 AI-Native 后台管理系统，也是往上写业务的全栈开发底座。源码自部署，不是在线服务
architecture: 混合语言。Python 写业务和 AI，Rust 做实时网关和桌面端内核，TypeScript 做界面

fits:
  - 想有一套自己的后台，让员工用对话查数据、改数据
  - 用 Python 和 Vue 做业务系统，不想从登录、权限、日志写起
  - 认同“让每门语言做最擅长的事”，想要一个 Python + Rust 配合的完整样板
  - 数据要留在自己的服务器，模型自己选，内网模型也行
not_fits:
  - 只要一个写文档、做表格的通用 AI 助手
  - 要拖拽表单、可视化流程设计、自定义报表
  - 要现成的 MCP 服务、知识库（RAG）或面向会员的 AI 客服

ai:
  engine: 自建，在后端里直接调用业务接口，不经过 MCP
  who: 仅员工。有效权限 = 本人权限 ∩ 管理员给 AI 开放的接口，数据范围照样生效
  read: 直接回答
  write: 先列出改动，本人批准后只执行一次
  tools: 530 个后台接口都标了读写和是否建议开放；模型按需搜索，一次最多拿到 5 个
  setup: Docker 部署自带；登记一个模型，再一键设为只读，写接口另外开
  models: OpenAI 兼容的对话接口，效果随模型不同

stack:
  backend: Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2（异步）, Granian, 21 个 starter 组件
  admin_web: Vue 3, TypeScript, Element Plus    # 员工，接口前缀 /admin-api
  desktop: Tauri 2, Rust, React 19              # 会员，接口前缀 /app-api
  mobile: uni-app, Vue 3, TypeScript            # 会员，接口前缀 /app-api，手机网页与微信小程序
  gateway: Rust, Axum                           # 可选，人多时替后端推送实时消息
  database: MySQL（默认）, PostgreSQL, TiDB, OceanBase, openGauss, KingbaseES, 达梦
  cache_and_queue: Redis, RabbitMQ, Kafka

run: Docker Compose v2.20 以上，Python 3.12；试用 2 核 4 GB 内存；四条命令见“快速开始”
limits:
  - 真实收款没有用正式商户号验证过，手机端只接了模拟付款
  - 微信小程序只通过了构建检查，没有真机验证
  - 日常用 MySQL 开发，换其他数据库前先在自己的环境完整验证
planned:
  - AI 客服与知识库、AI 问数、AI 工作流、MCP 入口
  - 企业官网与独立站、购物车与优惠券、订阅计费
  - 手机真实付款、公众号、轻量进销存、设备接入
```

| 要做什么 | 先读 |
| --- | --- |
| 安装、启动、部署 | [docs/](docs/) |
| 写代码、加模块、跑测试 | [AGENTS.md](AGENTS.md) |
| 后端业务 | `dushan-backend/module_<模块>/`，样板是 [module_product](dushan-backend/module_product/) |
| 框架组件 | `dushan-backend/framework/starter_<组件>/public.py` |
| 建表脚本 | `dushan-backend/sql/<数据库>/<模块>/` |
| 管理端页面 | `dushan-frontend/apps/web-ele/src/views/<模块>/` |
| 桌面端 | [dushan-deskbase/AGENTS.md](dushan-deskbase/AGENTS.md) |
| 实时网关 | [dushan-gateway/README.md](dushan-gateway/README.md) |
| 手机商城 | [dushan-mall/README.md](dushan-mall/README.md) |

</details>

---

## 🤖 AI-First PR 审查机制

我希望这个项目从一开始就拥抱 AI 协作，这也是超级个体提升开发效率的关键。

```mermaid
sequenceDiagram
    actor Developer as 提交者
    participant Agent as AI 编程助手
    participant Local as 本地检查
    actor Maintainer as 项目维护者

    Developer->>Agent: 1. 照 AGENTS.md 改代码
    Agent->>Local: 2. 跑相关测试与 Lint
    Local-->>Agent: 3. 返回结果
    Agent-->>Developer: 4. 生成自检摘要
    Developer->>Maintainer: 5. 提交 PR 并贴上摘要
    Maintainer->>Maintainer: 6. 用 Agent 复查，再人工过一遍
    Maintainer->>Developer: 7. 手动合并入库
```

- 协作贡献指南：[`CONTRIBUTING.md`](CONTRIBUTING.md)
- PR 提交说明模板：[`.github/pull_request_template.md`](.github/pull_request_template.md)
- 给 AI 编程助手的规矩：[`AGENTS.md`](AGENTS.md)
- 报告安全问题：[`SECURITY.md`](SECURITY.md)

---

## 💰 开源与付费边界

为确保本项目的长期健康运转与资金自我造血，我们明确了如下边界。不加入会员，也能完整使用：

| 公开开源版 | 会员增值包 (知识星球，即将上线) |
| :--- | :--- |
| • GitHub / Gitee 完整公开代码仓，全部功能<br>• 七种数据库的建表脚本与部署文档<br>• 给 AI 编程助手看的 `AGENTS.md` | • harness 工程资产包的使用授权：规则库、架构约束、代码样板、检查器<br>• 知识星球答疑与架构设计指导 |

---

## 🤝 致谢

本项目直接用到了以下优秀的开源项目，向它们致敬：

[FastAPI](https://github.com/fastapi/fastapi) · [SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy) · [Pydantic](https://github.com/pydantic/pydantic) · [Granian](https://github.com/emmett-framework/granian) · [Axum](https://github.com/tokio-rs/axum) · [Tauri](https://github.com/tauri-apps/tauri) · [Vben Admin](https://github.com/vbenjs/vue-vben-admin) · [Element Plus](https://github.com/element-plus/element-plus) · [uni-app](https://github.com/dcloudio/uni-app)

**喜欢这个思路，就点一颗 Star。这是我们继续做下去的动力。**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/boundless-dark.webp">
  <img src="docs/images/readme/boundless-light.webp" width="100%" alt="山有尽，创造无界">
</picture>

## 📄 License

[MIT](LICENSE)。随附的第三方组件与素材沿用[各自许可](THIRD-PARTY-NOTICES)。由**渡山无界**维护。
