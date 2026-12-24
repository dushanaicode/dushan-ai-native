# 如何启动

先确认[环境要求](environment.md)。命令都从仓库根目录开始。

## 用 Docker 启动

**首次部署**，依次运行三行。

Ubuntu、Debian，包括 Windows 的 WSL：

```bash
sudo apt install -y python3-bcrypt python3-yaml
python3 docker/prepare.py --origin http://localhost:18080
docker compose -f docker/app/compose.yaml up -d --build
```

Windows 装了 Docker Desktop，或者 macOS：

```bash
python -m pip install bcrypt PyYAML
python docker/prepare.py --origin http://localhost:18080
docker compose -f docker/app/compose.yaml up -d --build
```

第一行装的是生成配置要用的两个 Python 包，装过就跳过。以后再启动，只需要最后一行。

空数据库会自动建表并写入初始数据，不用再导入 SQL。第一次要下载依赖并构建镜像，进度就显示在当前终端里。命令结束后看一下状态：

```bash
docker compose -f docker/app/compose.yaml ps -a
```

MySQL、Redis、后端、前端四个服务都显示 `healthy` 后，打开 <http://localhost:18080>。用户名和初始密码在 `Temp/docker-runtime/credentials.json` 里，分别是 `admin_username` 和 `admin` 两个字段的值。登录后按提示改密码，不要把这个文件发给别人。

## 让 AI 助手开口说话

准备一个 OpenAI 兼容的模型密钥，然后在管理端：

1. 打开「AI 助手 → 供应商与模型」，新增供应商。协议选“OpenAI Chat Completions”，地址填接口的根地址，通常以 `/v1` 结尾，不要带 `/chat/completions`。填好密钥并启用。
2. 在同一页登记模型并启用。输出上限要小于上下文上限，具体数字看模型的说明。
3. 打开「AI 助手 → 接口权限」，点「一键设为只读（推荐）」，再点「保存」，在弹出的核对窗口里确认。
4. 回到首页，问一句“现在一共有多少名员工？”。

做完这四步，它能查、不能改。想让它也能改数据，见[启用 AI 助手](../AGENTS.md#启用-ai-助手)。

## 本地启动

| 部分 | 步骤 | 启动后 |
| --- | --- | --- |
| 后端 | [安装、建库、配置、启动](../AGENTS.md#后端) | `http://127.0.0.1:48080/health` 返回 200 |
| Web 管理端 | [安装与启动](../AGENTS.md#管理端) | 打开 `http://127.0.0.1:5777` |
| DeskBase | [安装与启动](../AGENTS.md#deskbase) | 弹出桌面窗口 |
| 手机商城 | [安装与本地运行](../dushan-mall/README.md#安装与本地运行) | 浏览器能看到商品列表 |

后端的 48080 端口只在本地启动时才能从浏览器访问。用 Docker 部署时，健康检查在容器里进行，看 `ps -a` 的状态就行。

桌面端用会员账号登录。连哪个后端写在 `dushan-deskbase/config.toml` 的 `server.url` 里，默认是本地启动的 `http://127.0.0.1:48080`。后端用 Docker 部署时，改成 `http://localhost:18080` 再启动桌面端。自己写配置启动的后端，还要先[放行桌面端来源](../dushan-deskbase/docs/server.md)。

## 常见问题

### 拉取镜像超时或连不上

国内网络经常连不上 Docker Hub。给 Docker 配一个镜像加速地址，重启 Docker，再运行一遍启动命令，已经下好的不会重来。

```json
{
  "registry-mirrors": ["https://docker.m.daocloud.io"]
}
```

- **Docker Desktop**：打开 Settings → Docker Engine，把上面这一项加进去，点 Apply。
- **Linux 和 WSL**：写进 `/etc/docker/daemon.json`，文件里原有的内容要保留，然后运行 `sudo systemctl restart docker`。

例子用的是 DaoCloud 的公共加速服务，工作日白天可能比较慢，也可以换成你自己的地址。启动用到的镜像都固定了摘要，Docker 会核对下载的内容，换地址不会换掉镜像。

### 构建时出现 `SIGKILL` 或退出码 137

内存不够，系统把构建进程停掉了。先关掉其他占内存的程序。服务器可以加 4 GB 交换空间再重试：

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
```

### 端口被占用

部署会用到本机三个端口，哪个被占用就换哪个：

| 用途 | 默认端口 | 用这个变量换 |
| --- | --- | --- |
| 网页 | 18080 | `NATIVE_HTTP_PORT`，首次生成配置时的 `--origin` 也要写新端口 |
| MySQL | 13306 | `NATIVE_MYSQL_PORT` |
| Redis | 16379 | `NATIVE_REDIS_PORT` |

例如网页换成 18090：

```bash
python3 docker/prepare.py --origin http://localhost:18090
export NATIVE_HTTP_PORT=18090
docker compose -f docker/app/compose.yaml up -d --build
```

PowerShell 用 `$env:NATIVE_HTTP_PORT = '18090'` 设置变量。换过端口以后，每次开新终端都要先设好同样的变量，再运行 `docker compose`。

### 提示“目标目录已存在，拒绝覆盖”

说明已经生成过配置，直接运行 `docker compose` 那一行。不要删除 `Temp/docker-runtime/`：里面的密码和数据库是一套，删掉重新生成，新密码连不上旧数据库。

### 桌面端提示“连不上服务器”

先看后端有没有启动，再看 `dushan-deskbase/config.toml` 里 `server.url` 的地址和端口对不对：本地启动是 `http://127.0.0.1:48080`，Docker 部署是 `http://localhost:18080`。改过地址要重新启动桌面端。

### 桌面端提示“服务器拒绝了桌面端来源”

后端配置里没有放行桌面端，照[这份说明](../dushan-deskbase/docs/server.md)补上，再重启后端。

### 左侧菜单没有图标

菜单图标由浏览器从 `api.iconify.design` 在线加载。刚打开时稍等一下，或者刷新页面。内网连不上这个网站时图标不显示，不影响使用。

### 改过的管理员密码忘了

`credentials.json` 里只有初始密码。在登录页点「忘记密码」，用绑定的邮箱或手机收验证码重设，前提是邮件或短信已经配好。

其他员工忘了密码，管理员在「系统管理 → 用户管理」里重置就行。最初那个管理员账号受保护，别人改不了它的密码，所以上线前先给它绑好邮箱或手机。

### AI 助手提示没有可用的模型

供应商和模型要分别启用，两个开关都打开才能用。

### 想用内网里的模型

默认只能连公网的 HTTPS 地址。内网地址要先批准：打开 `Temp/docker-runtime/application/application.yaml`，把 `private_origins: []` 改成模型的协议、主机和端口，不带路径：

```yaml
private_origins: ["http://192.168.1.20:11434"]
```

重启后端（`docker compose -f docker/app/compose.yaml restart backend`），再到「供应商与模型」填 `http://192.168.1.20:11434/v1`。模型不需要密钥时，密钥栏随便填几个字母，不能留空。模型装在同一台电脑上时，也填这台电脑的内网 IP，填 `127.0.0.1` 连不上。

### 试用完想清空重来

下面的命令会**删除全部数据**，确认不要了再运行，然后删掉 `Temp/docker-runtime/`：

```bash
docker compose -f docker/app/compose.yaml down -v
```

下一步：[如何部署](deployment.md)
