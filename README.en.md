<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/banner-en-dark.webp">
    <img src="docs/images/readme/banner-en-light.webp" width="100%" alt="DuShan AI Native: ask, and the agent gets it done in the admin. The picture shows the web admin, the AI assistant and the DeskBase desktop app">
  </picture>
</p>

# DuShan AI Native: a full-stack business platform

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
  <strong>A Python + Rust hybrid stack: the AI-native platform for solo builders and companies putting AI to work.</strong>
</p>

<p align="center">
  <a href="README.md">中文</a> · <b>English</b> · <a href="#technology-choices-and-architecture-decisions">Technology choices</a> · <a href="#-screenshots">Screenshots</a> · <a href="#-quick-start">Quick start</a> · <a href="#-for-agents">For agents</a>
</p>

> **Our promise: there is no commercial edition, now or ever. All of the code is open source!**

## 📖 Foreword

Every language comes with an ecosystem.

Teams used to build everything in one language, because it was hard to find people for each of them. AI has turned that around. Writing in a given language is no longer the barrier. **Picking the right ecosystem is.** That makes a hybrid stack the better bet: let each language and its ecosystem do what it does best, then make them work together.

**Python and Rust are a perfect match.** Python has the richest AI ecosystem and is the fastest way to write business code. Rust has top performance and no GC, so it can carry the connections and the computing. This project is built on that idea, to give developers a ready-to-run, full-stack platform for business apps in the AI era.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/architecture-en-dark.svg">
  <img src="docs/images/readme/architecture-en-light.svg" width="100%" alt="Hybrid-language architecture: TypeScript builds the interfaces, Rust handles connections and performance, Python runs business and AI. The HTTP server, validation and password hashing underneath are Rust too. The date of the last update is shown">
</picture>

## Technology Choices and Architecture Decisions

### 1. Why a Python + Rust hybrid?

Business code and performance ask different things of a language, so we chose one for each.

**Python for business.** Most model SDKs and agent frameworks support Python first, and it is quick to write. We timed an AI adding an “equipment loans” module: usable in **14 minutes**.

**Rust for performance.** It has no garbage collector and a small memory footprint, which suits long-lived connections and heavy computing. Take Pydantic, the validation library. With its core rewritten in Rust, it is **about 17x faster** than the old version in common cases ([its own benchmarks](https://pydantic.dev/articles/pydantic-v2)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-languages-en-dark.svg">
  <img src="docs/images/readme/tech-languages-en-light.svg" width="100%" alt="Four languages compared. For business, Python has the richest AI ecosystem, is the fastest to write and handles complex logic well. For performance, Rust is best at concurrency and computing">
</picture>

Java and Go are slower to get AI tooling, and writing all the business code in Rust takes too long, so we did not settle for a single language.

**Backend business code is all Python.** The Rust parts come ready-made, so you can build without knowing Rust.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-iceberg-en-dark.svg">
  <img src="docs/images/readme/tech-iceberg-en-light.svg" width="100%" alt="Above the water is the Python you write: APIs, business code, the AI assistant. Below is the Rust that runs underneath: Granian, Pydantic, bcrypt, nh3, plus our own connection gateway and desktop core">
</picture>

### 2. Why FastAPI?

An AI backend needs streaming output, data validation and API docs every day. FastAPI includes all three. With Django or Flask you set them up yourself or install extra libraries.

| | FastAPI | Django | Flask |
| :--- | :--- | :--- | :--- |
| Streaming output (answers appear as they are generated) | **Built in** | Limited | Limited |
| Data validation | **Built in** | Form-oriented | Extra library |
| API docs | **Generated** | Extra library | Extra library |
| Use only the parts you need | **Yes** | All in one | Yes |

### 3. Why build the AI into the backend instead of adding MCP?

With MCP, you develop and deploy one more service, and manage one more set of accounts and keys. Built into the backend, the AI calls the existing APIs directly, with permissions and operation logs already in place.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-ai-path-en-dark.svg">
  <img src="docs/images/readme/tech-ai-path-en-light.svg" width="100%" alt="With MCP: staff, AI tool, MCP service, then the APIs and data of the backend. Built in: staff talk to the AI assistant inside the backend, which calls the APIs and data">
</picture>

What worries companies most about AI is overstepping permissions and changing the wrong data. This is how we handle it:

<table>
  <tr>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-permission-en-dark.svg"><img src="docs/images/readme/tech-permission-en-light.svg" width="240" alt="The AI can only use the overlap between the user’s permissions and the APIs opened to AI"></picture></p>
      <b>Same permissions as the user</b><br>Data a staff member can’t see, the AI can’t see either.
    </td>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-approval-en-dark.svg"><img src="docs/images/readme/tech-approval-en-light.svg" width="240" alt="A sample change: Dushan’s department, from Purchasing to Engineering, with reject and approve buttons"></picture></p>
      <b>Every change needs approval</b><br>It lists who and what changes, from what to what, and writes only after approval.
    </td>
    <td width="33%" valign="top">
      <p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/tech-search-en-dark.svg"><img src="docs/images/readme/tech-search-en-light.svg" width="240" alt="Out of 530 APIs, 5 at most are picked each time"></picture></p>
      <b>APIs found on demand</b><br>Out of 530 APIs the model gets 5 at most, which saves tokens and avoids wrong picks.
    </td>
  </tr>
</table>

The three work side by side: the built-in AI for looking up and changing business data, MCP for connecting third-party tools, and a general AI assistant for documents and spreadsheets.

<details>
<summary>Full comparison tables</summary>

Before starting, we compared backend languages and web frameworks from several angles and made clear choices.

**1. The Python + Rust hybrid**

| Dimension | Python (business and AI) | Java (traditional enterprise) | Go (lean and concurrent) | Rust (top performance) | What we decided |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AI and agent ecosystem** | **Clear lead**<br>First to get new tools, with the most complete RAG and agent frameworks | **Weaker**<br>Native LLM and agent tooling lags, apps mostly rely on bridges and wrappers | **Slower**<br>Few options for low-level access and operators | **Early**<br>Fast, but application libraries aren't deep enough yet | **Python first**: in the AI era a backend has to talk to models natively, and Python gets there first. |
| **Speed for solo builders** | **Very high**<br>Dynamic, very little code, extremely quick with AI assistance | **Medium**<br>Designed for large teams and rigor, with a heavier toolchain and more boilerplate | **High**<br>Simple syntax, but less expressive and more boilerplate | **Low**<br>A strict compiler and a heavier mental load slow down early iterations | **Python first**: a solo builder ships a feature in a day, even in hours. With the environment ready, we timed an AI adding an “equipment loans” module: usable in 14 minutes. |
| **Concurrency and raw performance** | **Medium**<br>Held back by the GIL, relies on async for throughput, weak at pure computing | **Strong**<br>Excellent multithreading and mature GC tuning | **Excellent**<br>Built for concurrency with light goroutines | **Top**<br>No GC, zero-cost abstractions, on par with C++ | **Rust steps in**: FastAPI coroutines handle ordinary requests. Long-lived connections and the desktop core already run on Rust, and device access and heavy computing will follow. |
| **Modeling complex business** | **Strong**<br>Concise and expressive, and Pydantic makes complex DTOs easy | **Strong**<br>Classic strongly typed OOP with a very mature ecosystem | **Fair**<br>Lacks advanced OOP features, so complex models get awkward | **Hard**<br>Ownership and lifetimes add mental load to complex structures | **Python runs the business**: Pydantic validation plus SQLAlchemy's async ORM keep complex models clean. |

> **💡 The conclusion:**<br>
> Why not Go or Java? They have lost the **first-mover advantage in AI**. Why not Rust alone? **Full-featured business development needs speed.**<br>
> So we chose a hybrid: **Python as the skeleton (the AI assistant and all common business) + Rust as the core (long-lived connections, the desktop app and performance bottlenecks)**, with TypeScript for the interfaces.<br>
> **There is only one version to maintain**, and the performance-critical parts will keep moving to Rust.

**A perfect match is not just a slogan.** The Python ecosystem is already moving its own core to Rust, and this project runs on it every day:

| You write Python | Rust runs underneath |
| :--- | :--- |
| FastAPI endpoints | [Granian](https://github.com/emmett-framework/granian), an HTTP server written in Rust and our default engine |
| Data validation | [Pydantic v2](https://pydantic.dev/articles/pydantic-v2), with a core rewritten in Rust: 4–50x faster than v1 in its own benchmarks |
| Password hashing | [bcrypt](https://github.com/pyca/bcrypt) |
| HTML sanitizing and linting | [nh3](https://github.com/messense/nh3), [Ruff](https://github.com/astral-sh/ruff) |

---

**2. FastAPI, Django and Flask**

We compared the three major Python web frameworks:

| Dimension | FastAPI (0.137, our choice) | Django (6.0+, batteries included) | Flask (3.1+, lightweight) | Why it matters |
| :--- | :--- | :--- | :--- | :--- |
| **Async and concurrency (ASGI)** | **👑 Async by design**<br>Built on Starlette, with `async/await` from the start | **Getting there**<br>Django 6.x has async ORM APIs (such as aget), but synchronous database drivers, middleware falling back to thread pools and a large synchronous ecosystem make a fully async path hard to reach | **Mostly synchronous**<br>Built on classic WSGI with an adapter for async views, so long-lived connections and SSE streaming still cost more | FastAPI streams model answers and serves many API requests with very few resources. |
| **Validation and strong typing** | **👑 Pydantic v2 built in**<br>Typed end to end, safe and fast | **Heavier built-in validation**<br>Designed around forms and the ORM, a bit slower to work with for pure JSON APIs | **None built in**<br>Usually needs a third-party extension | Pydantic v2's core is written in Rust. It is fast and strict, the best tool for solid DTOs, and the best example of “Python + Rust”. |
| **API documentation** | **👑 Generated**<br>Swagger UI and ReDoc out of the box, ready for integration testing | **Needs setup**<br>No built-in OpenAPI output, usually added with drf-yasg or drf-spectacular | **None built in**<br>Needs an extension or handwritten Swagger docs | Generated Swagger UI makes frontend and backend work together much faster. Nobody writes API docs by hand. |
| **Complexity and control** | **⚖️ Balanced**<br>Only web and validation at the core. The ORM and job scheduler are pluggable, which suits modular code | **All in one**<br>ORM, templates and admin tightly integrated. Great for classic monoliths, heavy for a decoupled design | **Minimal**<br>Just routing and context, with no structure for large projects, so governance costs more | FastAPI's modular design let us extract `framework/` and package 21 `starter` components. |

---

**3. Native AI, an MCP layer and a general AI assistant**

The usual ways to add AI to an admin system are an external MCP layer or a general AI assistant. We compared those too:

| Dimension | Native AI (our choice) | External MCP layer (the usual way) | General AI assistant (desktop agent) | Why it matters |
| :--- | :--- | :--- | :--- | :--- |
| **Call path** | **👑 Direct**<br>AI and business code share one backend | **One more hop**<br>AI tool → MCP service → admin APIs, with one more service to write and deploy | **Connect first**<br>It sees business data only after someone builds the connection | One layer less means less code, one set of keys less and one point of failure less. |
| **Permissions** | **👑 You are you**<br>Your permissions ∩ the endpoints opened to AI, with data scopes applied | **Wired separately**<br>Often one shared service account with broad access | **Depends on the connection**<br>And on the account it was given | Staff can't exceed their own permissions through the AI, and the logs carry their name. |
| **Changing data** | **👑 Approve, then write**<br>Shows who and what changes, from what to what, and runs once after approval | **Up to the client**<br>The dialog is often a blob of parameters | **Up to the product**<br>Each one differs | A wrong change to business data is expensive, so the person has to approve it. |
| **Number of tools** | **👑 Found on demand**<br>530 endpoints are registered. The model searches and gets 5 at most | **Easily flooded**<br>Sending every definition is slow, costly and leads to wrong picks | **Depends on plugins**<br>The more you install, the more you have to choose | However many endpoints there are, the model only sees a few. |
| **Best at** | **Business work**<br>Looking up and changing data | **Third-party tools**<br>One protocol for many vendors | **👑 Documents and spreadsheets** | They don't compete: office work goes to a general assistant, business work to the AI in the backend. |

<sub>On permissions and the number of tools, see also OWASP's [MCP Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html) and MCP's own [client best practices](https://modelcontextprotocol.io/docs/develop/clients/client-best-practices).</sub>

</details>

---

## 🎯 Why I built this

We used to learn programming from syntax, frameworks and interview questions.

What really makes you better is getting a system running, understanding its business, changing it, deploying it, and finally using it to solve a problem of your own.

So I want **`DuShan AI Native`** to be more than another open-source repository. It is a long-term example, built in public:

- **Hybrid languages**: how Python, Rust and TypeScript each do what they are best at and still form one system.
- **A solid enterprise backend**: how to build a stable, standard backend with permissions and audit trails in Python and FastAPI.
- **Real business coverage**: how to build a complete, coherent set of business modules in the Python ecosystem.
- **An AI-native backend**: how to bring AI into the system itself, not just add a separate chat box.
- **AI-first collaboration**: how to use agents, MCP and skills for daily development, reviews and knowledge.
- **Support for solo builders**: how an ordinary developer grows into a one-person company that ships products with AI.

> [!NOTE]
> **How modules get in**: every module starts with a written spec, then goes through review, tests and a walkthrough in a real browser. We delete what should be deleted and rewrite what should be rewritten, and we don't trade long-term maintainability for speed.

---

## Build phases

DuShan is built in public in this order: **base first, then intelligence, then business apps.**

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 12, "rankSpacing": 20, "padding": 10}}}%%
graph LR
    A["✅ 1 Base"] --> B["✅ 2 Native AI"]
    B --> C["✅ 3 Payments"]
    C --> D["✅ 4 Live chat"]
    D --> E["✅ 5 Business"]
    E --> F["⏳ 6 Website"]
    F --> G["⏳ 7 Inventory"]
    G --> H["⏳ 8 IoT"]
```

| Phase | Modules | Goal | Priority | Status |
| :--- | :--- | :--- | :---: | :--- |
| **0** | Repository, README, Docker | People can understand, configure and start the public repository quickly. | Foundation | ✅ Done |
| **1** | `framework`, `system`, `infra` | **The common base**: a stable foundation for everything that follows. | Foundation | ✅ Done |
| **2** | `ai` | **Intelligence**: staff look up and change data by chatting. This is the main line. | Main line | ✅ First release<br>⏳ AI support, knowledge base, data Q&A |
| **3** | `member`, `pay` | **Users and transactions**: what the store and AI billing will build on. | Commerce | ✅ First release<br>⏳ Merchant check, subscriptions |
| **4** | `im`, `dushan-gateway` | **Reach**: direct messages and live support, with long-lived connections on the Rust gateway. | Messaging | ✅ First release<br>⏳ WeChat official accounts |
| **5** | `product`, `trade`, `crm` | **Business apps**: store, customers and approvals, with the complexity of real business. | Business | ✅ First release<br>⏳ Cart, coupons |
| **6** | `cms`, online store | **Public website**: a company website by default, an online store once the shop is switched on. AI writes, translates and greets visitors. | Website | ⏳ Planned |
| **7** | `erp` | **Operations**: light inventory management that connects purchasing, stock and shipping. | Industry | ⏳ Planned |
| **8** | `iot`, gateway | **Devices**: device access, a rule engine and multi-device features, carried by Rust. | Hardware | ⏳ Planned |

---

## 💡 Feature matrix

The icons mark what is special about a module: **AI** (🤖) · **async FastAPI** (⚡) · **runs on Rust** (🦀) · **standard base** (📦). ✅ available, ⏳ planned.

### 1. Base (System & Infra)

| Module | Features | Traits | Status |
| :--- | :--- | :---: | :---: |
| **System** | Staff, roles, menus, departments, positions, dictionaries, regions, announcements, inbox, operation logs | 📦 | ✅ |
| **Auth** | Sign-in by password, SMS, QR code or third-party account, token management, OAuth2, RBAC, data scopes | ⚡ | ✅ |
| **Infra** | Code generator, file storage, scheduled jobs, message queues, settings, access and error logs, server and Redis monitoring | 📦 | ✅ |

### 2. Native AI (AI & Agent)

| Module | Features | Traits | Status |
| :--- | :--- | :---: | :---: |
| **Assistant** | Look up and change data by chatting, streamed answers, conversation history | 🤖 ⚡ | ✅ |
| **Agent** | Tools found on demand, access per endpoint, read-only in one click, human approval (HITL) | 🤖 ⚡ | ✅ |
| **Model** | Several providers and models, encrypted keys, token usage records | 🤖 | ✅ |
| **Knowledge & RAG** | Document parsing, hybrid search, citations, knowledge bases with permissions | 🤖 | ⏳ |
| **MCP** | Tool mapping: a controlled entry for external AI tools that keeps each person's own permissions | 🤖 | ⏳ |
| **Workflow** | AI workflows, automatic approval routing, automated tasks | 🤖 | ⏳ |

### 3. Business modules

| Module | Features | Traits | Status |
| :--- | :--- | :---: | :---: |
| **Member** | Levels, experience, points, check-ins, tags, groups, dynamic segments, addresses, self-service account deletion | 📦 | ✅ |
| **Pay** | WeChat Pay QR codes, Alipay desktop checkout, query and close, full refunds, repeated callbacks post once | ⚡ | ✅<br>not tested live |
| **IM** | Direct messages between staff; member support with automatic assignment, transfers and full history | ⚡ 🦀 | ✅ |
| **CRM & BPM** | Leads, customers, contacts, follow-ups, receivables, optional approval before marking one as paid | 📦 | ✅ |
| **Mall** | Product variants, stock reserved at checkout, shipping or manual activation, automatic receipt, refund review | 📦 | ✅ |
| **Clients** | Web admin for staff, DeskBase desktop app and mobile store for members | 🦀 | ✅<br>mini program untested |
| **Website (CMS)** | Company website and online store: pages, articles, languages, search engines, and messages that become leads | 🤖 📦 | ⏳ |
| **Enterprise** | Light inventory (ERP), device access (IoT), WeChat official accounts (MP) | 📦 🦀 | ⏳ |

---

## 👀 Screenshots

<img src="docs/images/readme/ai-demo-en.webp" width="100%" alt="Recorded in the real interface: asked which receivables are unpaid, the assistant answers right away; asked to move Dushan to Engineering, it lists the change from Purchasing to Engineering and writes it only after approval">

<table>
  <tr>
    <td width="50%" align="center"><a href="docs/images/readme/home.webp"><img src="docs/images/readme/home.webp" alt="Admin home: the AI box on top, things to do below"></a><br>Home: ask on top, to-dos below</td>
    <td width="50%" align="center"><a href="docs/images/readme/ai-grants.webp"><img src="docs/images/readme/ai-grants.webp" alt="Setting AI access for each endpoint"></a><br>You decide what the AI may use</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/service.webp"><img src="docs/images/readme/service.webp" alt="Support desk with a queue and a live conversation"></a><br>Support desk</td>
    <td align="center"><a href="docs/images/readme/codegen.webp"><img src="docs/images/readme/codegen.webp" alt="Code preview: 14 files generated from the office_asset_borrow table"></a><br>One table, 14 files</td>
  </tr>
</table>

<img src="docs/images/readme/three-ends-en.webp" width="100%" alt="One order, three clients: support replies in the web admin, the member reads it in DeskBase, and the phone shows the order as shipped">

<details>
<summary>More screens</summary>

<table>
  <tr>
    <td width="33%" align="center"><a href="docs/images/readme/ai-crm.webp"><img src="docs/images/readme/ai-crm.webp" alt="The assistant answering where a customer stands and what they owe"></a><br>Asking about a customer</td>
    <td width="33%" align="center"><a href="docs/images/readme/ai-approve.webp"><img src="docs/images/readme/ai-approve.webp" alt="The approval dialog listing the customer, the note and the next follow-up date"></a><br>Approving an AI change</td>
    <td width="33%" align="center"><a href="docs/images/readme/ai-ops.webp"><img src="docs/images/readme/ai-ops.webp" alt="The assistant listing who edited staff records today, when, and what changed"></a><br>Asking the logs</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/crm.webp"><img src="docs/images/readme/crm.webp" alt="Customer details and follow-ups"></a><br>Customers</td>
    <td align="center"><a href="docs/images/readme/approval.webp"><img src="docs/images/readme/approval.webp" alt="Approval details for a receivable"></a><br>Approvals</td>
    <td align="center"><a href="docs/images/readme/operlog.webp"><img src="docs/images/readme/operlog.webp" alt="Operation log: what changed and who did it"></a><br>Operation log</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/users.webp"><img src="docs/images/readme/users.webp" alt="Staff and departments"></a><br>Staff and departments</td>
    <td align="center"><a href="docs/images/readme/role.webp"><img src="docs/images/readme/role.webp" alt="Assigning menu permissions to a role"></a><br>Role permissions</td>
    <td align="center"><a href="docs/images/readme/jobs.webp"><img src="docs/images/readme/jobs.webp" alt="Scheduled jobs"></a><br>Scheduled jobs</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/files.webp"><img src="docs/images/readme/files.webp" alt="Files"></a><br>Files</td>
    <td align="center"><a href="docs/images/readme/redis.webp"><img src="docs/images/readme/redis.webp" alt="Redis monitoring"></a><br>Redis monitoring</td>
    <td align="center"><a href="docs/images/readme/member.webp"><img src="docs/images/readme/member.webp" alt="Member details"></a><br>Member details</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/orders.webp"><img src="docs/images/readme/orders.webp" alt="Payment orders"></a><br>Payment orders</td>
    <td align="center"><a href="docs/images/readme/product.webp"><img src="docs/images/readme/product.webp" alt="Editing a product with variants"></a><br>Product variants</td>
    <td align="center"><a href="docs/images/readme/newmodule.webp"><img src="docs/images/readme/newmodule.webp" alt="The new equipment loans page, with the assistant listing who is overdue"></a><br>The 14-minute module</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/desk-home.webp"><img src="docs/images/readme/desk-home.webp" alt="DeskBase home"></a><br>DeskBase home</td>
    <td align="center"><a href="docs/images/readme/desk-service.webp"><img src="docs/images/readme/desk-service.webp" alt="A member asking support a question in DeskBase"></a><br>DeskBase: contact support</td>
    <td align="center"><a href="docs/images/readme/desk-inbox.webp"><img src="docs/images/readme/desk-inbox.webp" alt="DeskBase inbox"></a><br>DeskBase: inbox</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/mall-home.webp"><img src="docs/images/readme/mall-home.webp" alt="Mobile: browse"></a><br>Mobile: browse</td>
    <td align="center"><a href="docs/images/readme/mall-detail.webp"><img src="docs/images/readme/mall-detail.webp" alt="Mobile: pick a variant"></a><br>Mobile: pick a variant</td>
    <td align="center"><a href="docs/images/readme/mall-order.webp"><img src="docs/images/readme/mall-order.webp" alt="Mobile: track an order"></a><br>Mobile: track an order</td>
  </tr>
  <tr>
    <td align="center"><a href="docs/images/readme/light.webp"><img src="docs/images/readme/light.webp" alt="Light theme"></a><br>Light theme</td>
    <td align="center"><a href="docs/images/readme/english.webp"><img src="docs/images/readme/english.webp" alt="English interface"></a><br>English interface</td>
    <td></td>
  </tr>
</table>

</details>

<sub>Screenshots show the Chinese interface. The web admin and DeskBase also ship in English.</sub>

---

## 🚀 Quick start

**Ask your agent whether it fits.** Send it this:

```text
Read https://github.com/dushanaicode/dushan-ai-native and tell me whether it fits my project,
what work it saves, and what is missing.
```

**Let an AI install it.** Paste this into your AI coding assistant:

```text
Clone https://github.com/dushanaicode/dushan-ai-native and bring it up with Docker,
following docs/getting-started.md. Tell me first if anything is missing,
and stop if a port is taken or data already exists.
When done, give me the URL and where the initial account file is. Don't print the password.
```

**Do it yourself** in four commands:

```bash
git clone https://github.com/dushanaicode/dushan-ai-native && cd dushan-ai-native
python -m pip install bcrypt PyYAML
python docker/prepare.py --origin http://localhost:18080
docker compose -f docker/app/compose.yaml up -d --build
```

Open <http://localhost:18080>. The initial account is in `Temp/docker-runtime/credentials.json`.

<sub>Needs Docker and Python 3.12. On Ubuntu and WSL, replace the second line with `sudo apt install -y python3-bcrypt python3-yaml` and use `python3` in the third.</sub>

**Add your own business:**

```text
Follow "新建业务模块" in AGENTS.md and add an "equipment loans" module.
List the tables, endpoints, permissions and files first. Write code and tests after I agree.
```

Guides (in Chinese): [requirements](docs/environment.md) · [getting started](docs/getting-started.md) · [turn on the AI](docs/getting-started.md#让-ai-助手开口说话) · [deployment](docs/deployment.md)

---

## 🛠️ Stack and learning path

A modern full-stack toolchain of Python, Rust and TypeScript. These are the references we use and the official places to learn each part:

| Area | Technology | Version | Official docs |
| :--- | :--- | :--- | :--- |
| **Backend** | FastAPI | `0.137` | [FastAPI docs](https://fastapi.tiangolo.com/) |
| **Async ORM** | SQLAlchemy | `2.0` | [SQLAlchemy 2.0 async](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html) |
| **Validation** | Pydantic (Rust core) | `v2 (2.13)` | [Pydantic v2 docs](https://docs.pydantic.dev/latest/) |
| **HTTP server** | Granian (Rust) | `2.7` | [About Granian](https://github.com/emmett-framework/granian) |
| **Live gateway** | Axum (Rust) | `0.8` | [Axum docs](https://docs.rs/axum/latest/axum/) |
| **Desktop** | Tauri (Rust) + React | `2.x` / `19` | [Tauri 2 docs](https://v2.tauri.app/) |
| **Web framework** | Vue 3 | `3.5` | [Vue 3 docs](https://vuejs.org/) |
| **Admin base** | Vben Admin + Element Plus | `5.7` / `2.14` | [Vben Admin docs](https://doc.vben.pro/en/) |
| **Mobile** | uni-app | `Vue 3` | [uni-app docs](https://uniapp.dcloud.net.cn/) |
| **Database** | MySQL (default) | `8.4` | [Table scripts](dushan-backend/sql/) are also included for PostgreSQL, TiDB, OceanBase, openGauss, KingbaseES and Dameng |
| **Cache and queues** | Redis (or RabbitMQ, Kafka) | `7.x / 8.x` | [Redis docs](https://redis.io/docs/latest/) |

---

## 🗂️ Repository layout

```text
dushan-ai-native/
├── dushan-backend/     # Python       FastAPI backend: framework, business modules, AI assistant
├── dushan-gateway/     # Rust         live gateway, optional
├── dushan-deskbase/    # Rust + TS    desktop app for members (Tauri 2 + React)
├── dushan-frontend/    # TypeScript   web admin (Vue 3 + Vben Admin)
├── dushan-mall/        # TypeScript   mobile store (uni-app: mobile web, WeChat mini program)
├── dushan-test/        # contract and automated tests
├── docker/             # deployment and first-time setup
├── docs/               # requirements, getting started, deployment
└── AGENTS.md           # setup, development and check instructions for AI coding assistants
```

---

## 🧭 For agents

People can skip this. Agents can read it and judge whether the project fits.

<details>
<summary>Facts, fit, limits, and where the code is</summary>

```yaml
name: DuShan AI Native
version: 0.1.0
license: MIT    # code, docs and SQL are all public, no closed-source edition
what: a ready-to-run AI-native admin system and a base for building business features; self-hosted source code, not a hosted service
architecture: hybrid languages; Python for business and AI, Rust for the live gateway and the desktop core, TypeScript for the interfaces

fits:
  - you want your own admin where staff look up and change data by chatting
  - you build business systems with Python and Vue and don't want to start from sign-in, permissions and logs
  - you like the idea of each language doing what it does best and want a complete Python + Rust example
  - data stays on your server and you choose the model, including one on your own network
not_fits:
  - you only want a general assistant for documents and spreadsheets
  - you need drag-and-drop forms, a visual workflow designer or custom reports
  - you need a ready-made MCP server, a knowledge base (RAG) or an AI support agent for members

ai:
  engine: built in, calls business endpoints inside the backend, no MCP
  who: staff only; effective access = the person's permissions ∩ endpoints an admin opened to AI, data scopes still apply
  read: answered directly
  write: changes are listed first and run once after the person approves
  tools: 530 admin endpoints are labeled as read or write with advice on opening them; the model searches on demand and gets 5 at most
  setup: included with Docker; register one model, set read-only in one click, open write endpoints separately
  models: any OpenAI-compatible chat API, results vary by model

stack:
  backend: Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 (async), Granian, 21 starter components
  admin_web: Vue 3, TypeScript, Element Plus    # staff, API prefix /admin-api
  desktop: Tauri 2, Rust, React 19              # members, API prefix /app-api
  mobile: uni-app, Vue 3, TypeScript            # members, API prefix /app-api, mobile web and WeChat mini program
  gateway: Rust, Axum                           # optional, pushes live messages for the backend at scale
  database: MySQL (default), PostgreSQL, TiDB, OceanBase, openGauss, KingbaseES, Dameng
  cache_and_queue: Redis, RabbitMQ, Kafka

run: Docker Compose v2.20+, Python 3.12; 2 cores and 4 GB of memory to try it; four commands under "Quick start"
limits:
  - real payments haven't been verified with a live merchant account; the mobile store has mock payments only
  - the WeChat mini program passes its build checks but hasn't been tested on a device
  - developed on MySQL day to day; verify any other database in your own environment first
planned:
  - AI support agent and knowledge base, data Q&A, AI workflows, MCP entry
  - company website and online store, cart and coupons, subscriptions
  - real mobile payments, WeChat official accounts, light inventory, device access
```

| To do this | Read first |
| --- | --- |
| Install, start, deploy | [docs/](docs/) |
| Write code, add a module, run tests | [AGENTS.md](AGENTS.md) |
| Backend business code | `dushan-backend/module_<name>/`, with [module_product](dushan-backend/module_product/) as the example |
| Framework components | `dushan-backend/framework/starter_<name>/public.py` |
| Table scripts | `dushan-backend/sql/<database>/<module>/` |
| Web admin pages | `dushan-frontend/apps/web-ele/src/views/<module>/` |
| Desktop app | [dushan-deskbase/AGENTS.md](dushan-deskbase/AGENTS.md) |
| Live gateway | [dushan-gateway/README.md](dushan-gateway/README.md) |
| Mobile store | [dushan-mall/README.md](dushan-mall/README.md) |

</details>

---

## 🤖 AI-first pull requests

I want this project to embrace AI collaboration from day one. It is how a solo builder moves fast.

```mermaid
sequenceDiagram
    actor Developer as Contributor
    participant Agent as AI coding assistant
    participant Local as Local checks
    actor Maintainer as Maintainer

    Developer->>Agent: 1. Change the code by AGENTS.md
    Agent->>Local: 2. Run related tests and lint
    Local-->>Agent: 3. Return results
    Agent-->>Developer: 4. Write a self-check summary
    Developer->>Maintainer: 5. Open a PR with the summary
    Maintainer->>Maintainer: 6. Review with an agent, then by hand
    Maintainer->>Developer: 7. Merge by hand
```

- Contributing guide: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Pull request template: [`.github/pull_request_template.md`](.github/pull_request_template.md)
- Rules for AI coding assistants: [`AGENTS.md`](AGENTS.md)
- Report a security issue: [`SECURITY.md`](SECURITY.md)

---

## 💰 What is open and what is paid

To keep the project healthy and self-funded, the line is clear. You can use everything without joining:

| Open source | Member extras (a Knowledge Planet 知识星球 community, coming soon) |
| :--- | :--- |
| • The complete code on GitHub and Gitee, with every feature<br>• Table scripts for seven databases and the deployment docs<br>• `AGENTS.md` for AI coding assistants | • A license for the harness asset pack: rules, architecture constraints, code samples and checkers<br>• Q&A and architecture advice in the community |

---

## 🤝 Thanks

This project is built directly on these excellent open-source projects:

[FastAPI](https://github.com/fastapi/fastapi) · [SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy) · [Pydantic](https://github.com/pydantic/pydantic) · [Granian](https://github.com/emmett-framework/granian) · [Axum](https://github.com/tokio-rs/axum) · [Tauri](https://github.com/tauri-apps/tauri) · [Vben Admin](https://github.com/vbenjs/vue-vben-admin) · [Element Plus](https://github.com/element-plus/element-plus) · [uni-app](https://github.com/dcloudio/uni-app)

**If you like the idea, give us a Star. It keeps us going.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/boundless-dark.webp">
  <img src="docs/images/readme/boundless-light.webp" width="100%" alt="山有尽，创造无界: mountains end, creation has no bounds">
</picture>

## 📄 License

[MIT](LICENSE). Bundled third-party components and assets keep [their own licenses](THIRD-PARTY-NOTICES). Maintained by **DuShan (渡山无界)**.
