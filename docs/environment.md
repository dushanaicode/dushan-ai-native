# 环境要求

按你要做的事准备，不用全装。

## 只想跑起来（推荐）

| 软件 | 版本 | 用途 |
| --- | --- | --- |
| Docker Engine 与 Compose | Compose v2.20 或更高 | 运行全部服务 |
| Python | 3.12 | 首次部署时生成配置和初始账号，另装 `bcrypt`、`PyYAML` 两个包（[安装命令](getting-started.md#用-docker-启动)） |

MySQL、Redis 由容器提供，不用另装。部署会用到本机三个端口：`18080`（网页）、`13306`（MySQL）、`16379`（Redis），都只对本机开放，被占用时可以[换端口](getting-started.md#端口被占用)。

Windows 可以在 WSL 2 里装 Docker，我们用 Ubuntu 24.04 验证过。Docker 只装在 WSL 里时，先在 WSL 中进入仓库目录（例如 `/mnt/d/dushan-ai-native`），后面的命令都在那里运行。

**机器配置**：试用建议 2 核、4 GB 内存、20 GB 可用磁盘。最吃内存的是第一次构建镜像，大约要 3 GB；跑起来以后，全部服务空闲时约占 1 GB。镜像约占 2 GB 磁盘。

## 本地开发

| 部分 | 需要 |
| --- | --- |
| 后端 | Python 3.12、Poetry 2.5.1、uv、MySQL 8.4、Redis |
| Web 管理端 | Node.js 24、pnpm 10.33.4 |
| DeskBase 桌面端 | Windows、WebView2、C++ 生成工具、Rust 1.98 或更高、Node.js 24、pnpm 11.16.0 |
| 手机商城 | Node.js 24、pnpm 10.33.4；小程序另需微信开发者工具 |
| 实时网关（可选） | Rust 1.98 或更高 |

本地开发的默认端口：后端 `48080`，管理端 `5777`。

## 数据库

默认用 MySQL 8.4。也提供 PostgreSQL、TiDB、OceanBase（MySQL 模式）、openGauss、KingbaseES（PostgreSQL 模式）和达梦的[建表脚本](../dushan-backend/sql/)。换用其他数据库前，请先在自己的环境里完整验证一遍。

下一步：[如何启动](getting-started.md)
