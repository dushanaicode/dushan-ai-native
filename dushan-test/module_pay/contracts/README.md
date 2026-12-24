# 支付一期公共契约

本目录与 `dushan-backend/module_pay` 的公开类型一起冻结。并行开发只读这些文件。B 用模拟渠道，C 注入事实接收替身，D、E 按各自的完整 HTTP 请求及响应开发。所有示例都是测试数据，按单个场景读取。禁止导航到样例地址或将样例视为验签凭证。

## 契约入口

| 文件 | 用法 |
| --- | --- |
| [admin.json](admin.json) / [member.json](member.json) | 27 个员工接口、6 个会员接口。按 `method + path` 取 `request` 和完整信封 `response`。员工必须同时具备 `permissions` 中的全部权限，会员必须使用本人会话 |
| [models.json](models.json) / [schema.json](schema.json) | `requestModel` 和 `responseModel` 分别描述输入及 `data`。按类名找导入模块和 `$defs`。泛型 `PayPageRespVO[X]` 对应 `PayPageRespVO_X_`。约束及条件组合由类型和测试共同校验 |
| [actions.json](actions.json) / [edges.json](edges.json) | 四个合法与二十个非法付款动作，空页、未决、关单中、退款中、版本冲突、拒绝访问和金额、时间、ID 边界 |
| [menus.json](menus.json) / [errors.json](errors.json) / [states.json](states.json) | 目录、六页、二十个动作的 ID、父子关系、路径、组件和权限，25 个双语业务码及状态枚举。登录、授权和请求格式沿用公共错误 |
| [interfaces.json](interfaces.json) / [channel.json](channel.json) / [events.json](events.json) | 异步方法名与形参、内部不可变渠道快照及返回值、两个业务事件。内部 DTO 用整数 ID，事件 JSON 与 HTTP 均用字符串 ID |
| [local-config.json](local-config.json) / [capabilities.json](capabilities.json) | 隔离开发环境的 `config.models.pay` 完整示例和五项能力逐表动作。示例不含真实材料 |

在测试目录执行 `python -B -m pytest -q module_pay/contracts module_pay/foundation`。样例须能通过真实类型校验，响应须能逐字段序列化回样例，字段缺失、非法动作及错误权限组合均属契约变化。

### 通用 HTTP 约定

- 员工域和会员域分别要求 `ACCOUNT + admin` 和 `ACCOUNT + member`。会员 ID 只取 `SecurityContext.require().account_id`，主单和关联退款都按目标 ID 与本人 ID 查询。无权查看他人记录与不存在同码。
- GET 用查询串，写操作用 JSON。分页从 1 起，按创建时间和 ID 倒序。省略未使用的过滤条件，`createTime` 用两个同名查询参数表示 UTC 闭区间。单 ID 详情只传 `id`。
- 线上的键为小驼峰。所有响应键必有，允许空值的键写 `null`，列表无项写 `[]`。ID 是 1 至 9223372036854775807 的十进制字符串，无前导零。金额是 1 至 9999999999 的整数分，币种 `CNY`。时间用 UTC 无偏移 ISO 字符串。开关用整数 0 或 1，布尔值只用 `true/false`。
- `code=0` 只说明 API 调用成功。资金状态看 `data`。有可信的未决快照时返回它，无法确认快照时返回 `RESULT_UNKNOWN`。诊断字段 `reviewCode / lastCode / resultCode` 与实收的 `reasonCode` 用双语表中的 `name`，无诊断时为 `null`。退款的 `reasonCode` 只取 `CUSTOMER_REQUEST / ORDER_ERROR`。
- 响应设置 `Cache-Control: no-store`，关闭敏感正文日志。令牌、密钥、签名、码串、付款地址、上游原文不落库、不写日志和异常。查询和提交均重验资格及归属。

### 会员付款动作

仅本人 `OPEN` 单进入待付页。可选渠道只读 `products`。首次提交成功取得凭据时必须为 `OPEN + WAITING`，`version` 是主单版本，`expiresAt` 是不晚于订单期限的凭据截止时间。

| action | product 与 payload | 消费方式 |
| --- | --- | --- |
| `QR` | `WX_NATIVE` 已验签响应中的非空 `code_url` 原串 | 仅本地绘图 |
| `URL` | `ALI_PC` 完整已签名 GET 串，前缀精确为 `https://openapi.alipay.com/gateway.do?`，唯一非空签名、`sign_type=RSA2` 和 `method=alipay.trade.page.pay` | 宿主核会话、主机、路径和参数后只打开原串一次。拒绝凭据、端口、片段、重复字段、控制字符及额外跳转，界面只收打开结果 |
| `MOCK` | `MOCK` 的 `mockpay:<attemptId>`，十进制号等于本次尝试 ID | 仅本地绘制带模拟说明的二维码 |
| `NONE` | 任一产品，`payload` 必须为 `null` | 未决、重放或终态无新凭据，读取原单，必要时同步 |

`sync` 按原号查，在途每 5 秒单路执行，手动触发合并。版本冲突先 `get`。`CLOSING` 继续查，`CLOSED` 才确认取消。仅无复核且服务端证实付款时显示成功。断线、切换账号、退出或窗口销毁时撤销计时，清除载荷，丢弃过期响应。

## 后端实现与装配

以下模块路径均相对 `module_pay`。`module.toml` 按模块开关扫描配置、常量、DAL、API、服务、作业、消费方、工作负载、渠道包与回调处理器。`channel` 包含两个真实渠道、条件注册的模拟渠道及真实渠道共用的传输组件 `channel.transport`。`PayStartup` 注入校验器和消费方，逐项验证实际配置的商户材料。启用单一真实产品无需另一个产品的凭据。

| 归属 | 导出位置与实现 | 注册及注入 |
| --- | --- | --- |
| A | `config.pay_settings.PaySettings`、`config.pay_startup.PayStartup`、`spi.workload.pay_workload_capabilities.PayWorkloadCapabilities` | 受管配置、启动钩子、工作负载能力。配置与 Mapper 按类型 `Inject()` |
| B | `api.order.pay_order_api_impl.PayOrderApiImpl`、`api.refund.pay_refund_api_impl.PayRefundApiImpl` | 分别以 `@service(interface=PayOrderApi)` 和 `@service(interface=PayRefundApi)` 注册。接口位于同级 `pay_order_api`、`pay_refund_api` |
| B | `service.pay_fact_receiver.PayFactReceiverImpl` | `@service(interface=PayFactReceiver)`，接收方拥有确认事务。C 只依赖 `channel.contract.PayFactReceiver` |
| B | `spi.demo.demo_notice_handler.DemoNoticeHandler` | 实现 `spi.notice.pay_notice_handler.PayNoticeHandler`，`@service(providers=[PayNoticeHandler])`，负责 `app_code="DEMO"`。装配交易时由交易模块提供唯一的 `TRADE` 实现 |
| B | `channel.mock.mock_channel.MockChannel` | 实现 `channel.contract.PayChannel`，`@service(providers=[PayChannel])`，仅隔离 dev/test 且 `mock_enabled=true` |
| C | `channel.wechat.wechat_channel.WechatChannel`、`channel.alipay.alipay_channel.AlipayChannel` | 分别固定 `WX_NATIVE`、`ALI_PC`。各自实现 `PayChannel` 与 `config.credential_validator.CredentialValidator`，`@service(providers=[PayChannel, CredentialValidator])`，启动时执行 `validate_credentials` |
| C | `channel.transport.PayTransport` | 按类注册为 `@service`，进程内两种真实渠道共用，随应用退出释放连接及有界工作资源 |

实现类须显式继承注册的每个接口。服务按接口 `Inject()`，多个实现按 `list[PayChannel]`、`list[PayNoticeHandler]` 或 `list[CredentialValidator]` 注入，逐产品或应用精确匹配唯一实现。控制器用 `Depends(DiDependency(接口类型))`。配置前缀为 `NATIVE_PAY_`，模式与部署的 `dev/test/staging/prod` 一致。停用渠道仍须保留原身份和查退、验签材料。启动时逐一核对应用和消费者，含停用应用。缺少真实配置校验器、未知应用、重复或孤立绑定均拒绝启动。渠道按应用和产品判重。生产禁用模拟及沙箱。

### 初始化与收款

- 全量导入后在 `modules.enabled` 启用 `pay` 及其依赖，调度进程开启 `job.enabled` 和 `job.owner_enabled`。基础种子启用支付目录、六页、18 个普通按钮和三个每分钟作业。初装仅所有者拥有支付权限，无额外角色授权。支付种子只建停用的 `DEMO`，不预置渠道绑定。交易种子和交易模块一同启用，`TRADE` 初始停收且没有渠道。
- Docker 配置为 `mode=prod`、`mock_enabled=false`、`credentials=[]`、`callback_origin=null`。商户列表必须显式提供，空列表表示未配置商户，不能绑定渠道或收款。已有绑定即使停用，仍必须保留匹配的商户材料和回调地址。配置真实商户后，运营方需显式启用应用并绑定、启用相应渠道。
- `pay:demo-order:mock-pay` 和 `pay:order:mock-pay` 默认停用。仅在隔离模拟库，使用 [开发配置](local-config.json) 并在启动前执行 [开发脚本](dev-activation.sql) 启用这两个按钮。按钮开关不改变模拟驱动和路由的装配条件。生产初始化不加载该脚本。
- 停用应用只阻止新收款。保留历史绑定与调度，重启后继续按原单查询在途支付和退款，并派发待消费的业务通知。

### 路由导出

正式入口 `router:routers` 按应用的启动配置发布路由，包含 `controller.admin.admin_router:admin_router` 和 `controller.app.app_router:app_router`。公开回调单独挂载。仅在部署环境与配置模式一致、属于 `dev/test` 且 `mock_enabled=true` 时挂载模拟标记。普通操作方法与末段路径按接口样例逐条注册。

| 归属 | 导出符号 | 前缀 |
| --- | --- | --- |
| B 员工 | `controller.admin.<r>.<r>_controller:<r>_router`，`r` 依次为 `app, channel, order, refund, notice, demo_order` | 聚合 `/admin-api/pay`，子路由分别为 `/app, /channel, /order, /refund, /notice, /demo-order` |
| B 模拟标记 | `controller.admin.demo_order.demo_order_controller:mock_pay_router` | 子路由 `/demo-order`，只注册 `POST /mock-pay`，隔离条件同模拟实现 |
| 支付订单模拟标记 | `controller.admin.order.order_controller:mock_order_router` | 子路由 `/order`，只注册 `POST /mock-pay`，固定 TRADE，按主单和最新尝试核对，流水号为 `M{attemptId}` |
| B 会员 | `controller.app.<r>.<r>_controller:<r>_router`，`r` 为 `order, refund` | 聚合 `/app-api/pay`，子路由 `/order, /refund` |
| C 公开回调 | `controller.admin.notify.notify_controller:notify_router` | 独立聚合完整 `/admin-api/pay/notify`，只注册下述三个 POST |

回调仅有 `/wechat/{channelId}/payment`、`/wechat/{channelId}/refund` 和 `/alipay/{channelId}`，逐条声明 `RoutePolicy.public()` 与 `AccessLogPolicy(enabled=False)`。先限流、限体积、核内容类型。路径只定位候选。通过 `WorkloadApi.scope` 用 `pay.notify.lookup` 读绑定，验签后以 `pay.notify.accept` 交确认入口。只有 `COMMITTED` 或复核后的 `DUPLICATE` 可确认接收。微信 5 秒内返回空 204，非法请求 4xx、持久化未明 5xx。支付宝只回纯文本 `success` 或 `failure`。不等待业务消费或联网查单。

### 渠道与确认入口

全部类型位于 `channel.contract`。六个方法均为异步，参数名统一为 `request`。传入已核实的 `Binding` 和不可变原始交易快照，产品映射到 `WECHAT / ALIPAY / MOCK`。回调的 `NotifyRequest` 保留原始字节和有序、可重复的头，`kind` 为 `PAYMENT` 或 `REFUND`。支付宝普通支付通知按 `PAYMENT` 处理。

| 方法 | 输入 | 返回 |
| --- | --- | --- |
| `submit` | `PaymentRequest` | `SubmitResult`，含 `fact` 与 `payment_action`。只在已受理、无错误时发新动作，尝试 ID 须与请求相同 |
| `query`、`close` | `PaymentRequest` | `PaymentFact` |
| `refund`、`query_refund` | `RefundRequest`，绑定原交易号和同一商户退款号，全额 | `RefundFact` |
| `parse_notify` | `NotifyRequest` | 按通知类型返回 `PaymentFact` 或 `RefundFact` |

- `verified` 只列确已验证的证据，未取得的事实字段显式为空，禁止拿请求值冒充渠道回执。`SUCCESS` 必须有可信成功证据，核原号、绑定、流水、金额、币种和时间，退款再核退款号和原额。`PROCESSING` 保持在途，`REJECTED` 仅用于明确未生效，`CLOSED` 仅表示已关闭，`UNKNOWN` 保留占用、按原号查询。关单和普通支付通知均不能证明退款成功。
- `failure` 只取 `PROTOCOL_INVALID / PROVIDER_UNAVAILABLE / PROVIDER_REJECTED / FACT_MISMATCH` 或 `null`。无可信事实的协议错误抛受控业务异常，发出后结果未明返回 `UNKNOWN`。B 的 `accept_payment(fact)` 与 `accept_refund(fact)` 均返回 `COMMITTED / DUPLICATE / REJECTED / UNKNOWN`。C 不操作交易表。

### 业务事务与示例单

1. 先鉴权，按原键核创建人和全部业务内容，再为新写入核版本。`requestKey`、`bizRefundNo` 是调用方首次生成并复用的 32 位大写十六进制串。示例业务在校验启用会员后持有写事务，调用 `PayOrderApi.create_order("DEMO", requestKey, memberId, title, amountFen, "CNY")`。主单 `bizNo=requestKey`，期限首次创建起 15 分钟。返回 `PayOrderRespDTO`，凭 `order_id` 保存唯一示例单，任一步失败一并回滚。`get_order(app_code, order_id, lock)` 按应用和身份验归属。应用码只能由调用服务指定。TRADE 建单限启用会员本人，标题为“商城订单”加业务号。支付管理页直接关单、建退和重试固定 DEMO。
2. 提交服务锁主单，以主单和请求键回读原尝试。递增序号与写 `PREPARED` 在同一事务，确认后领取 `SENDING`，提交后才外调，再用短事务回写。确认服务原子写实收、尝试、主单和唯一事件。重复流水比对后回读，第二笔或已关后到账按 `REVIEW` 隔离，阻断自动资金动作。
3. 示例快照中 `id/version` 属示例单，`payOrderId/orderVersion` 属主单。标记请求按 `id,attemptId,version,orderVersion` 反查，核权限、隔离模式、模拟产品、本人关联、有效期限和状态。以尝试号固定流水及幂等键，经模拟通知验签和同一确认入口推进。重复标记回读原结果。不得直接写示例成功标志。`canMockPay/canRefund` 按当前员工授权、环境与交易资格计算。
4. 退款入口共用 `PayRefundApi.create_refund(app_code,order_id,biz_refund_no,amount_fen,reason_code,version)`，返回 `PayRefundRespDTO`，`get_refund(app_code,refund_id)` 和 `get_by_business(app_code,biz_refund_no)` 按应用查询。退款服务持有短事务。示例入口按示例 ID 反查，金额取已入账实收，对新请求在同一锁内核示例和主单双版本。公开方法的 `version` 仅为主单版本。两个 DEMO 入口都要求示例已入账且未退。示例页要求示例查询、退款查询和退款创建，退款页要求订单查询、退款查询和退款创建。首次写入前、首次领取及 `retry_refund(app_code,refund_id,version)` 重新领取前，均按主单应用调用 `verify_refund_approval` 只读核验，并确认付款通知已完成。TRADE 出款须同时有交易审核和支付权限。创建唯一退款记录和主单变为 `REFUNDING` 一起提交。外调复用 `out_refund_no`，明确未生效才可原号重试。退款成功、主单 `REFUNDED` 和退款事件同事务写入。
5. 领取、过期接管、失败回查、手动重试和消费均按应用调用 `is_applied` 锁业务行核账。派发先在短事务内领取并写起始日志，随后在同一服务身份、同库写事务内调用 `PayNoticeHandler.handle(PayEvent)`。处理器加入外层事务，不提交、不联网。支付事件的两个退款字段为空，退款事件两项必有。支付完成后才允许消费退款。示例标志按 `false/false → true/false → true/true` 递进，版本更新与通知 `DONE` 和成功日志一起提交，已完成的重复事件不增版本。

锁序固定为主单、尝试、实收、退款、业务行、通知、日志。先读映射，再锁定重验。`PayMapper.by_id/find` 读主库，`lock=True` 必须在调用方写事务内。`PayTaskMapper.due/claim/transition` 以到期时间及 ID 扫描，按旧版本和状态领取。回写核新版本、原令牌和未过期租约，无租约显式传 `token=None`。过期接管转 `UNKNOWN`。条件更新返回 `False` 时重新核对主库，不宣布成功。

按框架 `TransactionOutcome` 小写值持久化。`not_executed` 确认未执行才重试，`rolled_back` 只证明本地回滚，`committed` 包括提交后动作失败，`unknown` 先核主库及原号。外调一律不持数据库锁，未核实不得重发。

### 作业导出

B 在 `module_pay.job` 下注册以下 `@job` 处理器。空参数模型、每分钟触发、`source="module_pay"`，`key` 与 `capability` 相同。权限逐表查 [capabilities.json](capabilities.json)。

| key | 导出符号 | 工作范围 |
| --- | --- | --- |
| `pay.order.sync` | `pay_order_sync_job.PayOrderSyncJob` | 在途、未决、到期未提及待关主单 |
| `pay.refund.sync` | `pay_refund_sync_job.PayRefundSyncJob` | 在途和未决退款 |
| `pay.notice.dispatch` | `pay_notice_dispatch_job.PayNoticeDispatchJob` | 到期通知与过期租约核查 |

查单和查退按 1、3、5、10、30 分钟退避，长期未明持续查并告警。通知确认回滚且可重试时按 1、5、15、60、360 分钟重排，初次加五次仍失败转 `DEAD`。过期发送先查原号，调度器不重放资金写请求。
