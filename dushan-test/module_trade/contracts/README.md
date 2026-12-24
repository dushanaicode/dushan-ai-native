# 商城交易一期公共合同

本目录冻结单 SKU 直购、履约和整单原路退款。供商品、支付、交易、管理端、DeskBase 与七库共用。这里只提供接口形状、测试原型和虚构数据。支付模块仍负责渠道、资金账本和通知派发。交易不接公网回调，不提供手工置已付、改价、部分退款或自动发放权益的入口。

## 从样例接入

| 文件 | 使用方式 |
| --- | --- |
| [member.json](member.json) · [admin.json](admin.json) | 按 `method + path` 取请求、成功信封和权限。6 个会员入口、12 个交易管理入口，另含支付侧隔离模拟标记。每条是独立快照，取消、解除领取、发货是不同分支，不能串行执行全部样例。 |
| [schema.json](schema.json) | `requestModel` 和 `responseModel` 分别对应 `$defs` 中的请求及成功响应 `data`。按 `required` 判断必填，按类型判断能否为 null。`ReviewRefundReqVO` 按 `decision` 选一支。跨字段、权限和锁内条件另见本文和状态矩阵。 |
| [edges.json](edges.json) · [errors.json](errors.json) | 含开通、空页、付款待同步、驳回和出款各阶段，以及非法请求、重放冲突和失败信封。`invalidReplays` 与同路径会员样例成对读。`invalidRefundApprovals` 逐项改动已批准快照，`releaseChecks` 记录核实事实，`refundTimelines` 按申请 ID 列出动作。后三组为测试输入，不是客户端可提交的字段。 |
| [states.json](states.json) · [events.json](events.json) | 订单与申请分别列出初态、终态、触发方、前提及库存操作。`unchanged` 只描述核对中的行为。两份事件是同一笔实物订单的付款和退款事实。 |
| [interfaces.json](interfaces.json) | 跨模块异步方法按 `params` 顺序、类型和 `returns` 对接。各字段均显式传入，内部 DTO 不可变。 |
| [menus.json](menus.json) · [jobs.json](jobs.json) | 菜单按 `parentId` 组树。应用、作业种子、时限配置、处理器键和逐表授权供部署及调度使用。 |

在 `dushan-test` 按项目离线环境执行 `python -B -m pytest -p pytest_asyncio.plugin -c pytest.ini -m "not smoke" -p no:cacheprovider module_trade/contracts`。测试用项目 Pydantic 和 `Result` 往返样例，逐项比对 JSON Schema。支付事件沿用 `PayEvent` 的字段及退款配对校验，交易消费者只接受 `TRADE`。现有支付模块的单应用合同见 [支付合同](../../module_pay/contracts/README.md)，本文规定双应用接入后的差异。

## HTTP 与身份

- 普通业务响应 HTTP 200，必有 `code/message/data/error`。成功 `code=0`、`message="ok"`、`error=null`。失败由 `code` 分流，`data=null`，消息按语言返回。成功只确认本次调用，资金事实看快照。登录、权限、请求格式沿用公共错误。
- GET 使用查询串，POST 使用 JSON，小驼峰。分页必须有 `page ≥ 1`、`pageSize=1..100`，按创建时间、ID 倒序，返回 `items,total`。仅未使用的过滤项省略，`createTime` 为两个同名参数，按起止时间闭区间筛选，起点不得晚于终点。GET 分页用 `PageQuery`，时间先核无偏移 UTC 整秒原串，再由 `DateTimeRangeInput` 校验。POST 数值仍须严格匹配 JSON 类型。响应键均须出现，业务可空写 `null`，无记录写 `[]`。未知字段、错误类型、空白文本、缺键直接拒绝。
- HTTP 和事件 JSON 的 ID 均为无前导零的正十进制字符串，最大 `9223372036854775807`。内部 ID 为整数。所有金额为 `CNY` 整数分，单价和总额均为 `1..9999999999`。按锁内单价乘数量，不接收客户总额。时间统一 UTC 秒精度，示例 `2026-12-22T10:00:00`，不带偏移、Z 或小数秒。布尔值不能代替数字。
- `/app-api/trade` 只认 `ACCOUNT + member` 的当前会员。按订单 ID 和本人 ID 一起读取，售后经订单校验归属。非本人和不存在均报 `NOT_FOUND`，不接受买家 ID。`/admin-api` 只认 `ACCOUNT + admin`。身份域不能互换。返回 `Cache-Control: no-store`，禁止记录敏感正文。日志不收地址、联系方式、激活密钥、渠道原文或付款凭据。
- 错误段 `1_008_xxx_xxx` 归交易，子段 `001/002/003/004` 依次对应公共冲突、下单履约、售后、资金核对。`name` 为业务名，`messageKey` 同时用于 `zh-CN/en-US`，文案为 `zhCN/enUS`。支付自己的启停、渠道和重试错误仍用支付码。交易的 `FACT_MISMATCH` 在派发边界归类为支付同名受控冲突。

### 会员购买与查单

1. 沿用 `GET /app-api/product/category/tree`、`/spu/page`、`/spu/get`（后二者同属 `/app-api/product`）。公开详情增加必填正整数 `spuVersion` 与 `fulfillmentType`，逐 SKU 与汇总 `inStock` 都按可售量。不可售、零价、未明确交付方式不接单。商品管理端 SPU 保存与详情必须有交付方式，SKU 的 `stock` 仍是实有量，详情只读 `reservedStock/availableStock`，不得回传占用。
2. `order/create` 的 `MANUAL` 限 1 份，填写开通账号 `deliveryTarget`，显式传 `receiver=null`。`EXPRESS` 限 1–99 件，包邮、整单一个包裹，填 `receiver.name/mobile/fullAddress`，显式传 `deliveryTarget=null`。不得把口令作为开通对象。快照取成交时名称、规格、价格与交付方式，单规格无描述允许 `specText=null`。
3. `order/page` 可按 `orderNo/state` 筛选，创建回包丢失先查原号。`order/get` 展示本人交付信息、支付进度与申请历史，`refundState` 取最近一次申请，`refunds` 按新到旧返回。会员退款投影 `reviewNote` 仅 `REJECTED` 返回非空驳回说明，`REQUESTED/APPROVED/SUCCESS` 固定为 null。禁止透传员工批准备注、验收凭据、领取人或操作日志。`canPay` 允许打开收银台，是否还能提交由支付侧实时判定。
4. DeskBase 仅把当前会话标识和 `payOrderId` 交给已有 `/pay` 页。沿用 `/app-api/pay/order/{page,get,submit,sync,close}` 与 `/app-api/pay/refund/get`，返回订单后重读详情。交易 `paidAt` 在付款事件入账后填写，未消费的 `PAID` 仍显示待同步，`CLOSING` 仍显示关闭中。换账号、断线或退出后丢弃旧响应和表单。会员只能申请退款，不能发起出款。

### 员工履约与审核

- 订单页用 `order/page` 筛选，详情 `order/get` 供领取、解除、发货、登记开通、取消。订单动作的 `id/version` 是交易单及其版本。取消还校验支付主单 `payVersion`。模拟标记的 `id/version` 专指支付主单，`attemptId` 是最新尝试。
- 列表不含收件信息或开通对象。管理详情只有领取后持相应履约权限的当前领取人能看完整信息，其他情况两项均为 null。领取成功才可办理实物寄出或人工开通。
- `order/release` 在锁内核对版本、FULFILLING、有效实收和未冻结，以系统登记的发货或开通为唯一交付事实。本人解除返回待领取。他人接手须有解除、交接、领取及对应履约权限，原领取人停用时走同一入口。两者均须填写 `reason`。接手在一个事务中追加 RELEASE、CLAIM 两条日志，版本递增两次，成功信封的 `message` 特例为“请先与原办理人确认没有寄出”。原版本失效。
- `canRelease` 对本人表示解除，对他人表示接手。仅当前领取人能登记发货或开通，登记后不得解除或再次交付。
- `refund/page` 按交易单号、业务退款号、申请状态和创建时间筛选。`refund/get` 给出实收、交付与审核信息。`id/refundVersion` 指交易申请，`orderId/orderVersion` 指交易单，`payOrderId/payVersion` 指支付主单，`payRefundId/payRefundVersion` 指支付退款。申请号为 `bizRefundNo`。未建支付退款时，支付退款 ID、版本、状态为空。
- 驳回只走 `REJECT` 分支，理由必填，解冻履约。批准走 `APPROVE` 分支，锁内核实付款、全额和版本，普通申请用 `CUSTOMER_REQUEST`，确属订单错误选 `ORDER_ERROR`。未交付核实后 `evidenceRef=null`，已寄出登记退回验收号，已开通登记撤权凭据号。批准备注允许 null。审核页二次确认整单金额，客户端不能指定出款金额或退款号。
- 先提交批准、审核人、时间、凭据、支付版本和不可变退款意图，再退出事务发起出款。`APPROVED` 期间继续冻结。进程中断时，员工须确认“按原号继续退款”后提交现有 `resume`。按应用和原业务退款号查支付主库。已有记录只核对，包括未知、在途和明确失败。查询失败不得按查空处理。仅确实查无记录时，锁内核当前订单及申请版本、批准日志、原额、PAID、实收时间一致、无复核，且 `payVersion` 等于当前及批准时支付版本。正常退出交易事务后用原支付主单、原业务退款号、原额、批准原因码和批准时支付版本继续首次建退。不得另编号码或变更审批。最后重读详情。`retry` 查无记录仍报 RESULT_UNKNOWN。`FAILED + PAID` 且无复核才可 `retry`，复用原号并验最新支付退款版本。支付已成功、申请仍批准时显示到账待同步。支付退款 ID 可从查询展示，仅在成功事件事务登记，迟到回包不得覆盖终态。

## 一次业务意图只生效一次

- 确认购买时生成一次 32 位大写十六进制 `requestKey`，等于 `orderNo` 和支付 `bizNo`。申请时独立生成同格式 `applyKey`，等于 `bizRefundNo`。两个业务号各自全局唯一，支付尝试另用新键。先验身份，再核原键和完整的不可变请求，包括提交版本、商品、数量、确认价、交付方式、开通对象或完整收件信息。申请比对原订单、提交版本及理由。同人同键同文回读原结果，即使后来变价、下架或已付款也不重新占用。同人同键异文报 `KEY_CONFLICT`。新申请仅限无活动申请且未成功退款的订单，驳回后在有效期内另用新键。
- 新建在同一主库写事务中，按 `TRADE` 锁应用并查业务号，已有支付单先锁单、核映射，孤立数据停止处理。新键才锁商品占用，再由支付核启用会员并创建主单，保存交易单及首条日志。任一步失败一并回滚。交易沿用支付首次给出的 `expires_at`。
- 存量先读映射，再按支付主单 → 尝试 → 实收 → 支付退款 → 交易单 → 申请 → 通知 → 派发日志的顺序锁所需行，最后按 SPU → SKU 操作库存。同层按 ID 升序，锁后刷新。条件更新核 ID、原状态和版本，恰好一行才成功。申请变化也推进订单版本。每次有效转换追加一条日志，`timeline` 按订单版本升序。发起或审核申请时记录相同订单前后状态，退款到账同时结清申请与订单，只记一次。按交易 `refundId` 分别还原申请，只允许一笔活动申请。仅驳回后可换新 ID 再申请，成功后禁止再申请。`refundState` 对照最近发起的一笔。
- 人工重报需按原版本日志、经办人和目标字段核对，证据不全报 `VERSION_CONFLICT` 并刷新。未执行或已回滚仅证明对应本地步骤未生效。已提交先回读，未知先查原键、原号与日志，无法证明时返回 `RESULT_UNKNOWN`。批准后查无支付退款行只能由员工确认后按上述 `resume` 条件继续首次建退。禁止自动重复外部交付和出款。

## 商品与支付边界

**库存。** `module_product/api/stock/product_stock_api.py` 的 `ProductStockApi` 加入调用者写事务。每次核身份和授权、锁 SPU 再锁 SKU、检查行数、同事务推进 SPU 版本。没有独立 SKU 版本。占用快照的 `spu_version` 是确认时的版本，`spec_key` 保存原组合。释放和交付按原 ID、原数量操作，不要求仍上架、价格或版本不变。库存 API 不负责业务去重，交易在首次有效转换中调用。持续满足 `0 ≤ reserved_stock ≤ stock ≤ 2147483647`，可售量为两者之差。

| 操作 | 实有 | 占用 | 触发 |
| --- | ---: | ---: | --- |
| `reserve` | 0 | +q | 新单创建 |
| `release` | 0 | −q | 确认关闭或交付前全退成功 |
| `consume` | −q | −q | 发货或开通登记 |

付款、解除领取、退款申请、出款失败和收货不动库存。已交付的退款不自动回补，实物退回验收后单独手动盘入。占用期间禁止移除对应 SKU、删除商品、改变交付方式或把实有改到占用以下。

**支付双应用。** 沿用 `module_pay/api/order/pay_order_api.py`、`api/refund/pay_refund_api.py` 和 `spi/notice/pay_notice_handler.py`。应用码只允许 `DEMO/TRADE`，由调用服务确定，不从 HTTP 接收。仅装支付时只有 DEMO，导入交易种子须同时装配交易。启动按码一一核对应用和消费者，包括停用应用。拒绝重复、未知、孤立绑定和缺失消费者。按 `(app_id, product)` 判重，列表、配置开关、渠道选择、回调和历史查询都按真实应用隔离。任一应用启收都要求调度可用。停收仍保留历史查退和派发。

- DEMO 建单沿用原员工权限和示例记录，TRADE 限本人，启收且至少一个可用渠道才新建。固定标题为“商城订单”加业务号。`has_applied_receipt` 由 `paid_seq` 非空判定，通知和出款另核底层有效实收。查询限定应用、归属及用途。交易页取消先短事务核双方版本，退出后调支付关单，再新事务重锁核实。支付管理页原直接关单、创建退款、重试入口拒绝 TRADE。
- 交易侧 `module_trade/spi/notice/trade_notice_provider.py` 的 `TradeNoticeHandler` 显式实现 `PayNoticeHandler`，声明 `app_code="TRADE"`，以 `@service(providers=[PayNoticeHandler])` 注册。DEMO 和 TRADE 均实现 `verify_refund_approval`、`is_applied` 和 `handle`。领取、接管、失败核账、手动重试和消费均精确选同应用消费者。`is_applied` 只锁业务行核对日志，不能推进业务。`handle` 只加入派发写事务，不提交、不联网、不回调派发服务。
- 核对事件号、应用、业务号、支付主单 ID、会员、原实收、金额、币种和发生时间。`PAID` 的两个退款字段全空。`REFUNDED` 两字段必有，付款通知已 DONE，申请已批准且原号一致。首次采用派发方核验的支付退款 ID，后续须与登记值一致。日志 `refundId` 是交易申请 ID，事件 `refundId` 是支付退款 ID。相同事件同事实重放不增版，乱序等待前件，矛盾转人工核账。业务状态、库存、交易日志、通知 DONE 和派发成功日志一次提交。
- 仅部署和支付配置同属隔离 dev/test 且 `mock_enabled=true` 时，显式启用 TRADE，绑定并启用 `MOCK / LOCAL_MOCK`，按隔离脚本启用模拟按钮。支付侧 `POST /admin-api/pay/order/mock-pay` 核 TRADE、原单与最新尝试、期限、版本、无复核及 `OPEN/WAITING/MOCK`，事务外经模拟渠道和事实接收入口入账。重复标记核原流水。仅 MOCK 样例的 `tradeNo` 为 `M{attemptId}`，`outTradeNo` 是虚构的 32 位大写十六进制号。生产不挂载该路由。真实收款另行联验。

### 出款前的只读核验

支付按**锁定的支付主单**所属应用精确选择唯一 `PayNoticeHandler`。调用 `await verify_refund_approval(order_id, biz_no, member_id, biz_refund_no, amount_fen, currency, reason_code)`。参数取支付主单 ID、原业务号、会员 ID、固定业务退款号、实收全额、币种和退款原因码，类型与失败码见 `interfaces.json`。通过返回 `None`。支付不导入交易模块，不接收 HTTP 传入的批准标志、金额或凭据。

1. 交易和支付服务分别重验下表全部出款权限。支付在自身写事务中依次锁 `pay_order → pay_attempt → pay_receipt → pay_refund`（退款行已存在时）。锁内重读，核应用、原尝试、实收 APPLIED、原额与币种、无复核，核已有退款属于该应用和实收，再调提供者。付款通知须为 DONE，如需锁通知，在业务行之后锁。
2. 提供者加入同一事务，仅锁行、重读和校验，不写、不提交、不联网。TRADE 按支付主单 ID 锁 `trade_order`，再锁该单原 `trade_refund`，核业务号、会员、付款已入账、申请归属、APPROVED 及不可变退款号、金额、币种、原因码。核同单同申请的 APPROVE 记录。待履约须确未交付且无凭据，已寄出核退回验收号，已开通核撤权号。批准时把凭据号同步留在已有 APPROVE 日志的 `reason` 供核对，不记原件或批准备注，订单时间线对此项固定返回 null。DEMO 仍锁示例单并核原资格，不要求交易申请。
3. 没有批准、履约状态不允许出款时抛支付 `NOT_REFUNDABLE`。错单、错号、错额、币种、原因或凭据与原审批不符时抛支付 `FACT_MISMATCH`。失败立即停止本次写入和外调，不能把未通过核验当作已受理。相同业务键已有结果时按原身份和完整意图回读，不重新发送。并发查空不能证明无人正在首次建退。支付侧在应用及主单锁内按原号串行复核，异人或异文冲突后刷新原申请。

| 支付事务 | 核验位置 |
| --- | --- |
| 首次新建（含员工确认续建） | 支付主单 PAID，核批准时支付版本，同实收无其他退款。核验通过才插入 PREPARED 并把主单改为 REFUNDING。 |
| 首次领取发送 | 新事务重锁，限 PREPARED + REFUNDING。再次核验后才可 `claim_send`。失败保留先前已提交的事实，禁止发送。 |
| 明确失败后重试 | 限 FAILED + PAID，验最新退款版本，按原退款行恢复业务号、商户退款号和意图。核验通过才可改 REFUNDING、`claim_send`。 |

只有领取提交已确认后才能退出事务调用渠道。交易锁内禁止调用建退或重试。查退和通知消费不能替代出款前的检查。

### 支付实施交接（C 路）

以下路径相对 `dushan-backend/module_pay/`。本合同不包含生产实现。

- `spi/notice/pay_notice_handler.py` 在 `PayNoticeHandler` 增加 `verify_refund_approval`、`is_applied`。`spi/demo/demo_notice_handler/demo_notice_provider.py` 的 `DemoNoticeHandler` 实现同一协议，保留示例资格及版本检查。交易提供者由交易域实现。
- `config/pay_startup.py` 的 `validate_consumer/validate_bindings/validate` 按应用校验唯一提供者。`service/pay_notice_service_impl.py` 的 `_lock/_consume` 和退款服务按同一应用规则选择，不能取列表首项。
- `api/refund/pay_refund_api.py`、`api/refund/pay_refund_api_impl.py` 与 `service/pay_refund_service.py` 同步按应用建退、查退、按号找回和重试的签名。`service/pay_refund_service_impl.py` 的 `create/_previous` 核原意图并在首次写入前调用核验，`retry` 传入原退款与版本，`_send` 在两条领取分支中重验。复用 `service/pay_ledger_service_impl.py` 的 `paid(lock=True)` 与 `claim_send`，仅提交后调用 `_invoke`。
- `controller/admin/refund/refund_controller.py` 的 `create/retry` 和 `service/pay_demo_order_service_impl.py` 的 `refund` 固定 DEMO，示例上下文不得流入 TRADE。同步 `dushan-test/module_pay/contracts/interfaces.json` 和 `test_pay_contracts.py::test_events_and_protocol_signatures`，补实际拒绝路径无写入、无外调的测试。

## 授权与种子

`permissions` 全部满足后再按锁内事实叠加 `conditionalPermissions`。员工路由、服务、页面动作和种子使用同一权限串，`can…` 只控制展示。只有查询权限不能写。初装不授普通角色，交易目录 `/trade` 下只有订单与退款审核两页，详情为抽屉。交易菜单保留 `10000000800000..10000000899999`，排序从 `109000000` 开始。支付模拟按钮 `10000000500305` 归支付订单页，默认停用，独立于 DEMO。支付应用 `10800000020001` 默认停用，无渠道。

| 操作 | 必须同时满足 |
| --- | --- |
| 订单读写 | `trade:order:query`，写再加对应 action。领取按方式再验 ship 或 complete。接手须 release、`trade:order:handover`（`10000000800108`）和领取所需权限。员工取消再加 `pay:order:query + pay:order:close`。 |
| 售后查看、驳回 | `trade:order:query + trade:refund:query`，驳回另加 `trade:refund:review`。 |
| 批准、核对出款、失败重试 | 在驳回所需三项上再加 `pay:order:query + pay:refund:query + pay:refund:create`。失败重试还需 `pay:refund:retry`。 |

交易审核判断是否有权退款、是否已验收退货或撤销权益。支付授权控制谁可动用原实收及重试。单给审核权会把业务判断扩大为资金权限，单给支付权会绕过履约审核。因此两域服务入口都核交集，同一员工可以同时持有，不接 BPM。已批准意图中的原单、原额和固定号由交易服务提供，接手人不得冒用原创建人。

## 时限与作业

`jobs.json` 的 `constants` 仅保留支付超时、核对间隔和扫描批量。`config` 给出 infra 的“商城交易时限”分类和参数种子。通过参数配置页面修改，每次判断时由服务通过 `ConfigApi.get_value("system", key)` 读取当前值，显式传给交易规则。值为 1 至 90 的十进制正整数字符串，不含前导零、符号、空格或小数。缺失、停用分类、类型错误和越界均报公共业务码 `ERROR_CONFIGURATION`（502），不使用种子值兜底。

| 参数键 | 安装初值 | 按 UTC 判断 |
| --- | --- | --- |
| `trade.auto_receive_days` | 14 | 仍处于 SHIPPED 的订单以 `shippedAt + 当前天数` 为自动确认时刻。会员和管理详情返回同一计算结果，已完成或已退款的交付历史不重算。 |
| `trade.self_refund_days` | 7 | COMPLETED 且仍可申请的订单，限 `now < completedAt + 当前天数`。截止时刻起不受理新申请。未完成订单不套此时限。 |

配置修改对未结束的订单生效，既可缩短也可延长。已受理的申请、已提交的状态转换及同一意图的重放不因改值而改写。合同样例按安装初值展示。例如，`2026-12-22T10:30:00` 发货的订单，初始自动确认时刻为 `2027-01-05T10:30:00`。仍在途时改为 2 天，下一次判断即按 `2026-12-24T10:30:00` 核验。完成后第 8 天，时限由 7 调至 9 天时，符合其他条件的订单可以申请。

两个作业共用 `seed` 参数和空参数模型，主库按 `(next_check_at,id)` 每轮最多 50 单，逐单短事务重验。游标按旧时间、版本与状态条件更新，不增业务版本。结束置空，冻结或待核对移到下一周期，避免阻塞后续订单。未知提交结果停止本轮并报 `JobResultUnknown`。只允许一个调度 owner。

- 支付 `pay.order.sync` 负责 15 分钟到期关单。`trade.order.reconcile`（`10800000050001`，每分钟）从新单创建后 1 分钟起检查到期的 `WAIT_PAY`，覆盖收银台提前关闭。仅查主库，不发渠道请求。只有 `CLOSED`、无复核且无已应用实收才取消并释放。关单中、待派发、结果未知都不放库存。关单完成前付款胜出按已付处理，已关后异常到账转支付复核。
- `trade.order.receive`（`10800000050002`，每小时整点）只处理已发货实物。发货时登记原始期限。仍在途时随检查游标记录本次计算的期限，便于识别后续调短。首次检查不晚于发货后 1 天，未满足条件时将游标顺延至下一轮，避免缩短天数后仍等到旧期限。以当前收货天数重算期限，缩短时按新期限提前扫描，不等待原检查时间。期限到达且付款仍有效、无复核、无活动售后才完成，驳回后恢复检查。仅该作业为读取参数增加两个 infra 配置表的只读权限。
- 交易只声明两个同名能力。支付保留原查单、查退与派发能力。仅装配 TRADE 时由支付给 `pay.notice.dispatch` 追加 `dispatchExtension` 的动作，不重复注册，也不扩大商品公开目录读权限。
