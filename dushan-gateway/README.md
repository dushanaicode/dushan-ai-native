# 渡山 IM 网关

`gateway-im` 生成 `dushan-gateway`，只依赖本工作区的连接核心 `gateway-core` 和 Cargo.toml 中列出的外部库。使用 stable Rust 1.98 或以上版本。在本目录运行下列命令。测试会读取同一仓库的 `dushan-test/module_im/im_down_v1.json`。

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
```

## 首次部署

在仓库根目录使用现有 Docker Compose 环境。先准备域名和外部 TLS 证书。将公开源设为浏览器实际使用的规范 HTTPS 来源，省略默认端口和结尾斜杠。下例保持端口仅绑定本机。

```sh
export NATIVE_IM_WS_MODE=gateway
export NATIVE_PUBLIC_ORIGIN=https://admin.example.com:18443
export NATIVE_TLS_DIR=/srv/dushan/tls
python docker/prepare.py --origin "$NATIVE_PUBLIC_ORIGIN"
```

- `NATIVE_TLS_DIR` 中提供外部的 `fullchain.pem` 和 `privkey.pem`。如调整公开端口，同步设置 `NATIVE_HTTPS_PORT`。保持外部流量关闭，直到启动检查通过。
- 默认运行目录为 `Temp/docker-runtime`。首次准备会为 `secrets/im-token`、`secrets/im-signing` 和 `secrets/im-redis` 分别生成独立随机值。已有运行目录应由运维补齐三份独立凭据，采用每份 32 随机字节转十六进制、无换行的文件，保留原数据库与 Redis 身份。不要重跑初始化。环境变量提供模式时，应用配置保留空映射 `config.models.im: {}`，不再单独写入模式。
- 在同一 `secrets` 下提供 PEM 文件。专用 CA 证书命名为 `im-ca`，服务器证书及私钥为 `im-server-cert`、`im-server-key`，客户端证书及私钥为 `im-client-cert`、`im-client-key`。服务端证书须支持 serverAuth，DNS SAN 包含 `https`。仅给网关签发 clientAuth 证书。CA 私钥留在签发环境。文件只授予对应容器进程所需的读取权限，网关和后端使用 UID 10001。不要把凭据放进构建上下文或仓库。
- 应用标识和 WS 命名空间均为 `dushan-ai-native`。使用该部署的私有 Redis。首次准备会配置 `im-gateway` 订阅身份。已有环境按 [prepare.py](../docker/prepare.py) 的 ACL 增加独立用户，只放行 `HELLO`、`PING`、`SUBSCRIBE` 及精确频道 `dushan-ai-native:im:down:v1`，口令与 `im-redis` 一致。若需重载 Redis，安排维护窗口。
- 启动主机使用准备运行目录时的 Python 3 环境，确保 `python3` 能导入 `docker/prepare.py`。导出上述环境后运行 `sh docker/app/start.sh`。脚本顺序合并 `compose.yaml`、`compose.https.yaml`、`compose.gateway.yaml`，等待健康检查，核对后端生效的 WebSocket 来源名单、渲染结果及探针。三种受众的无效票都须转发到预期服务并收到 403。仅退出码 0 表示启动成功。客户端连接同源 `/api/ws`，每次重新签票。脚本按正式副本数重建网关，三类握手前后各枚举并逐台探测一次。数量、容器 ID 与地址的对应关系必须一致，枚举顺序可以变化。若报 `gateway_ready`，按失败 ID、数量或 `removed` 和 `added` 的差异排查。direct 在启动前和握手后均检查同项目遗留网关。
- `direct` 使用单独的部署配置。导出 `NATIVE_IM_WS_MODE=direct`，按相同方式准备新环境并启动。同样必须导出 `NATIVE_PUBLIC_ORIGIN`，HTTP 仅允许回环来源，HTTPS 需要外部证书。两种模式都在调用 Compose 前规范化来源，变更域名时同步更新后端 WebSocket 来源名单。此模式不加载网关覆盖文件，无需专用 CA 和网关凭据。原有显式 direct 示例可以继续使用基础 Compose 文件。

## 扩缩容与滚动重启

按 `com.docker.compose.oneoff` 标签区分正式副本与 `docker compose run` 创建的一次性容器。已停止的正式副本仍计入规模，缩容请用 `--scale`。已退出的一次性容器不计数、不探测、不抓取指标。若报 `unexpected_gateway`，按 ID 核实并显式停止仍在运行的额外网关，再重试。

以下命令在仓库的 `docker/app` 目录执行。沿用部署的环境、Compose 项目名、公开源和运行目录。先加载下列函数，后续命令都在同一个 POSIX shell 里运行。任何一步非零退出都要停止操作，核查失败项后再继续。

```sh
gateway_compose() {
    NATIVE_IM_WS_MODE=gateway docker compose -f compose.yaml -f compose.https.yaml -f compose.gateway.yaml "$@"
}
direct_compose() {
    NATIVE_IM_WS_MODE=direct docker compose -f compose.yaml -f compose.https.yaml "$@"
}
gateway_ids() {
    candidates=$(gateway_compose ps --all --quiet gateway) || return 1
    test -n "$candidates" || return 0
    rows=$(docker inspect --format '{{.Id}} {{index .Config.Labels "com.docker.compose.oneoff"}} {{.State.Status}}' $candidates) \
        || return 1
    printf '%s\n' "$rows" | while read -r id oneoff state; do
        case "$oneoff:$state" in
            False:*|false:*) echo "$id" ;;
            True:exited|true:exited) ;;
            *) echo "unexpected_gateway: $id $state" >&2; return 1 ;;
        esac
    done
}
check_replicas() {
    ids=$(gateway_ids) || return 1
    test "$(printf '%s\n' "$ids" | wc -w)" -eq "$1" || return 1
    for id in $ids; do
        echo "$id"
        docker exec "$id" dushan-gateway probe || return 1
    done
}
```

在 gateway 模式扩到两台。两个副本分别订阅同一个精确频道，按本机索引投递。HTTPS 通过共享区和 Docker DNS 更新地址，只对新握手轮询。未就绪副本可以拒绝请求，客户端需要退避并换票。不要开启上游重试。保持 Python local 单 worker。

```sh
export NATIVE_IM_WS_MODE=gateway
docker compose -f compose.yaml -f compose.https.yaml -f compose.gateway.yaml up -d --scale gateway=2 --wait --wait-timeout 60 && check_replicas 2
```

缩至一台会断开被移除副本上的连接。先确认剩余容量可承载全部流量。

```sh
check_replicas 2 && gateway_compose up -d --no-recreate --scale gateway=1 --wait --wait-timeout 60 && check_replicas 1
```

双副本滚动重启示例。先增加一台并验证，再逐台重启原容器。在另一终端观察入口和实际重连，DNS 更新有短暂延迟。以下命令适用于相同镜像和配置的重启，改挂载或换模式用维护窗口重建。

```sh
(
    set -e
    check_replicas 2
    old=$ids  # 只重启上一步已核验的正式副本
    gateway_compose up -d --no-recreate --scale gateway=3 --wait --wait-timeout 60
    check_replicas 3
    for id in $old; do
        docker restart --time 15 "$id"
        gateway_compose up -d --no-recreate --scale gateway=3 --wait --wait-timeout 60
        check_replicas 3
    done
    gateway_compose up -d --no-recreate --scale gateway=2 --wait --wait-timeout 60
    check_replicas 2
)
```

## 人工切换模式

仅由运维发起。以下步骤假设两个模式都保留同一 HTTPS 公开源。切换前记录当前账号、会话尾号、待确认请求和接待队列。沿用原数据库、Redis 和应用配置。不要重新运行 `prepare.py`、生成替代凭据、导入初始化 SQL 或删除卷。首次增配网关时按上文补齐缺少的凭据、证书和订阅 ACL，若需重载 Redis 也放在维护窗口内。原部署若在应用文件里显式写了 `ws_mode`，切换前先规划移除该项，维护时保留 `config.models.im: {}`，只从环境传入模式。

1. 先检查目标配置。在切入网关前核实两套证书、只读挂载和 Redis 授权。用下面对应方向的 `config --quiet` 校验组合，勿打印含凭据的完整配置。
2. 在外层入口暂停新的公开 IM 握手，保留运维验证通道。通知用户保存草稿并断开连接。按对应方向停止旧服务，更新部署环境里的唯一模式值，再运行启动脚本。重建后端和两层代理期间 HTTP 也会短暂中断。
3. 核验完成前保持流量关闭。按业务回执查待确认请求，核对签票、同 URL 重连、员工互发、历史尾号、当前队列与接待记录、撤权后零投递。确认 system、infra 仍在 Python，会员 HTTP 可读。失败时保留现场，修好后由运维重验，严禁自动改模式或按请求切后端。

**gateway 切回 direct** 时，先执行 `direct_compose config --quiet`，完成上述暂停与通知后执行以下命令。即使只启动基础和 HTTPS 组合，旧网关仍可能在运行，必须显式停止所有副本。

```sh
(
    set -e
    gateway_compose stop -t 15 gateway
    gateway_compose stop https frontend
    export NATIVE_IM_WS_MODE=direct
    sh start.sh
    direct_compose ps --all --orphans
)
```

**direct 切入 gateway** 时，先执行 `gateway_compose config --quiet`，完成暂停与通知后执行以下命令。首次启用网关默认启动一台，已有副本会按现存正式副本数重建。以下以两台为目标。

```sh
(
    set -e
    direct_compose stop https frontend
    export NATIVE_IM_WS_MODE=gateway
    sh start.sh
    gateway_compose up -d --no-recreate --scale gateway=2 --wait --wait-timeout 60
    check_replicas 2
)
```

示例中的子 shell 退出后不会改变父 shell 或持久部署配置。务必把已选的 `NATIVE_IM_WS_MODE` 同步到后续部署使用的环境，避免下次重启用错组合。

## 观测与告警

只在容器私网抓取每台的 `:9090/metrics`。按目标地址区分实例，避免轮流抓取服务名导致计数器混合。以下命令从 HTTPS 容器内逐台读取，不发布主机端口。

```sh
(
    set -e
    ids=$(gateway_ids)
    test -n "$ids"
    for id in $ids; do
        ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$id")
        echo "$id $ip"
        gateway_compose exec -T https curl -fsS --max-time 3 "http://$ip:9090/metrics"
    done
)
```

在现有巡检或告警系统中按实例应用以下条件。持续时间和阈值按部署容量调整。全断时没有指标可抓，必须同时检查实际副本数和探针可达性。

| 条件 | 指标与处置 |
| --- | --- |
| 持续未就绪或抓取失败 | 建议每 5 秒查一次 `/ready`，连续 3 次非 200 或副本数不足就告警。所有实例不可达、公开握手连续 503 时立即通知值班人员。核实 `/health`、内部 TLS、来源配置及 Python 复核，保持当前模式。 |
| 订阅离线 | `gateway_subscription_up` 为 0 表示当前订阅未通过确认和近期依赖复核。结合 `gateway_reconnects_total` 增量、`unready` 和 `resubscribe` 日志核对 Redis、频道及 ACL。 |
| 验签失败 | `gateway_dropped_total{reason="signature"}` 任意增长即告警，核对发布者与签名文件。不要打印密钥或信封。 |
| 队列持续丢弃 | `gateway_dropped_total` 的 `ingress_full` 或 `window_full` 连续两个巡检周期增长时告警。结合 `gateway_queue_peak` 的 ingress / window 峰值、`write_failed`、`expired` 和关闭码 1013 区分入口拥塞与慢窗口。 |
| 提交后发布异常 | 后端日志 `IM_GATEWAY_PUBLISH_FAILED` 按 `redis`、`timeout`、`no_subscriber` 分类。保留 HTTP 回执，核对历史补拉，勿重复创建消息。 |

`gateway_connections` 和 `gateway_pending_handshakes` 反映连接与握手额度占用。`gateway_check_duration_seconds` 按 consume、ready、session、delivery 分组，窗口内 `_count` 增量除以窗口秒数为调用率，`_sum` 增量除以同组非零次数增量为平均耗时。结合 `gateway_check_failures_total`、`gateway_delivered_total` 和关闭日志判断验票、复核及写出情况。重启后计数与峰值清零。两层代理关闭请求错误日志，前端访问日志只记状态和耗时，WS 不记访问日志。

## 运行边界

公开 IM 受众为 `im`、`im-service`、`im-member`。业务写入和历史查询仍走原 HTTP，`system`、`infra` 仍由 Python 处理。网关以双向 TLS 和独立服务凭据访问 `https://https:8443/internal/im/ws/consume` 和 `check`。消费超时须重新签票。Redis 只传带签名的提示，逐连接出队复核成功后才能写帧。

8080 只供容器网内 WS 转发。9090 的 `/health` 表示进程存活，`/ready` 要求精确订阅确认和近期依赖复核成功。每实例最多 100 个待握手、1,000 个连接，每应用同域账号合计 5 个窗口。单连接积压上限 64 条，写入时限 5 秒。慢连接或依赖异常关闭 1013，身份失效关闭 4001。停机摘除接入，发送 1001，最多等待 10 秒释放。若发送中断或超时，直接释放传输连接，以免关闭帧带出未发送的提示。

网关不可用时公开 IM 握手返回 503。页面保留断连提示，HTTP 结果以提交回执为准。恢复后客户端换票重连并按水位补拉。模式只在启动时确定，运行中不自动切换。
