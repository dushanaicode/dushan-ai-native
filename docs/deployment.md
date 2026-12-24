# 如何部署

## 首次部署

只在自己电脑上试用，按[用 Docker 启动](getting-started.md#用-docker-启动)就够了。要让别人也能访问，照下面做。

准备三样东西：一台 Linux 服务器（配置见[环境要求](environment.md)），一个已经解析到它的域名，这个域名的 TLS 证书。服务器在国内时，域名要先备案。

**1. 放好证书。** 新建一个目录，例如 `/srv/dushan/tls`，里面放两个文件：完整证书链 `fullchain.pem` 和私钥 `privkey.pem`。

**2. 写好设置。** 新建 `/srv/dushan/deploy.env`，换成你自己的域名和证书目录：

```bash
export NATIVE_PUBLIC_ORIGIN=https://admin.example.com
export NATIVE_TLS_DIR=/srv/dushan/tls
export NATIVE_IM_WS_MODE=direct
export NATIVE_HTTPS_BIND=0.0.0.0
export NATIVE_HTTPS_PORT=443
export NATIVE_HTTP_REDIRECT_PORT=80
```

`NATIVE_HTTPS_BIND` 不写就只有服务器自己能打开。域名带端口时，`NATIVE_PUBLIC_ORIGIN` 和 `NATIVE_HTTPS_PORT` 要写同一个端口。

**3. 启动。** 先装好[两个 Python 包](getting-started.md#用-docker-启动)，再到仓库根目录运行。第二行只在首次部署时用：

```bash
. /srv/dushan/deploy.env
python3 docker/prepare.py --origin "$NATIVE_PUBLIC_ORIGIN"
sh docker/app/start.sh
```

最后一行显示 `IM ready` 就是成功了。打开你的域名，用 `Temp/docker-runtime/credentials.json` 里的初始账号登录，按提示改密码。

以后重启、改设置、换证书，都是先运行第一行载入设置，再运行 `sh docker/app/start.sh`。

实时通知默认由后端直接推送，也就是上面的 `direct`。在线人数多了，可以换成 [Rust 实时网关](../dushan-gateway/README.md)。

## 上线前检查

- 首次登录后已修改初始密码，`Temp/docker-runtime/` 只有运维能读。
- 对外只开放 HTTPS 端口，数据库和 Redis 不暴露到公网。
- PostgreSQL 保持默认的“读已提交”隔离级别。
- 访问日志清理任务默认保留 1 天，错误日志默认 14 天，请按你所在行业的要求调整。
- 已经做过一次备份，并试着恢复过。

## AI 助手

默认已经带上，初始只读。登记模型、点「一键设为只读（推荐）」之后就能用，步骤见[启动说明](getting-started.md#让-ai-助手开口说话)。

加密供应商密钥用的主密钥在 `Temp/docker-runtime/secrets/ai.env`，请单独备份，丢了就要重新录入供应商密钥。

## 开通收款

默认部署不能收款。需要正式商户材料和 HTTPS 回调地址，配置后在管理端依次启用支付应用、绑定渠道、启用渠道。

## 发布手机商城

按[手机商城说明的“检查与发布”](../dushan-mall/README.md#检查与发布)构建。网页要用 HTTPS，建议和接口放在同一个域名下；小程序需要自己的 AppID 和已备案的域名。手机端目前只支持模拟付款，不要对外开放收款。

## 发布桌面端

先把 `dushan-deskbase/config.toml` 里的 `server.url` 改成你的域名，例如 `https://admin.example.com`，再按[桌面端说明的“开发与构建”](../dushan-deskbase/README.md#开发与构建)打包。地址会编进安装包，会员装好就能登录，不用自己填；还留着本机地址时，打包会直接报错。

## 备份与恢复

要备份三样东西：数据库、上传的文件、`Temp/docker-runtime/`。最后一样里有密码和 AI 主密钥，请放在安全的地方。对外服务的，先运行 `. /srv/dushan/deploy.env` 再做下面的操作。

**备份：**

```bash
docker compose -f docker/app/compose.yaml exec -T mysql sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql_root_password)" mysqldump -uroot --single-transaction --no-tablespaces "$MYSQL_DATABASE" > /tmp/backup.sql'
docker compose -f docker/app/compose.yaml cp mysql:/tmp/backup.sql ./backup.sql
docker compose -f docker/app/compose.yaml cp backend:/app/Temp/files ./backup-files
```

**恢复**会覆盖现有数据，先停掉前后端再做：

```bash
docker compose -f docker/app/compose.yaml stop frontend backend
docker compose -f docker/app/compose.yaml cp ./backup.sql mysql:/tmp/backup.sql
docker compose -f docker/app/compose.yaml exec -T mysql sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql_root_password)" mysql -uroot "$MYSQL_DATABASE" < /tmp/backup.sql'
docker compose -f docker/app/compose.yaml cp ./backup-files/. backend:/app/Temp/files
```

然后重新启动：对外服务的运行 `sh docker/app/start.sh`，本机试用的运行 `docker compose -f docker/app/compose.yaml up -d`。启动后把文件的归属改回来，不然新文件传不上去：

```bash
docker compose -f docker/app/compose.yaml exec -T -u root backend chown -R 10001:10001 /app/Temp/files
```

**换新机器**时，先把 `Temp/docker-runtime/` 放回仓库里的同一位置，按上面的步骤启动（不要再运行 `prepare.py`），等服务都正常了再恢复。

备份文件里有业务数据和个人信息，不要放进仓库。

## 版本升级

v0.1.0 是第一个公开版本，还没有升级步骤。以后每个版本要执行的 SQL 和配置变化都会写在[变更记录](../CHANGELOG.md)里，升级前先备份。
