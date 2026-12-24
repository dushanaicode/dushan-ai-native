import json
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI, Query
from httpx import ASGITransport, AsyncClient
from pydantic import (
    AfterValidator,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    StrictBool,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic.json_schema import models_json_schema

# isort: split
from framework.common.contracts import DateTimeRangeInput, SnowflakeId
from framework.common.page import PageQuery
from framework.common.schemas import BaseVO
from framework.starter_web.public import Result
from module_pay.controller.admin.order.vo.pay_order_detail_resp_vo import (
    PayOrderDetailRespVO,
)
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Count,
    Currency,
    RequestKey,
    ShortNumber,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.order_state_enum import OrderState as PayOrderState
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.definitions.enums.refund_state_enum import RefundState as PayRefundState
from module_pay.spi.notice.pay_event import EventId, PayEvent

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parent


def read(name):
    return json.loads((ROOT / f"{name}.json").read_text("utf-8"))


def valid_time(value: str) -> str:
    datetime.fromisoformat(value)
    return value


# 原型直接验证 JSON 线上值，ID 不接受数字，时间不接受偏移或小数秒。
Id = Annotated[
    str,
    Field(pattern=r"^[1-9][0-9]{0,18}$"),
    AfterValidator(SnowflakeId.format),
]
Utc = Annotated[
    str,
    Field(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$",
        json_schema_extra={"format": "date-time"},
    ),
    AfterValidator(valid_time),
]
Text32 = Annotated[str, Field(pattern=r"\S", max_length=32)]
Text64 = Annotated[str, Field(pattern=r"\S", max_length=64)]
Text128 = Annotated[str, Field(pattern=r"\S", max_length=128)]
Text256 = Annotated[str, Field(pattern=r"\S", max_length=256)]
Text512 = Annotated[str, Field(pattern=r"\S", max_length=512)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=99)]
Fulfillment = Literal["MANUAL", "EXPRESS"]
OrderState = Literal[
    "WAIT_PAY",
    "TO_FULFILL",
    "FULFILLING",
    "SHIPPED",
    "COMPLETED",
    "CANCELLED",
    "REFUNDED",
]
RefundState = Literal["REQUESTED", "APPROVED", "REJECTED", "SUCCESS"]
Actor = Literal["ADMIN", "MEMBER", "JOB", "PAY_NOTICE"]
Action = Literal[
    "CREATE",
    "CANCEL",
    "PAID",
    "CLAIM",
    "RELEASE",
    "SHIP",
    "COMPLETE",
    "RECEIVE",
    "AUTO_RECEIVE",
    "APPLY",
    "REJECT",
    "APPROVE",
    "REFUNDED",
]


class WireVO(BaseVO, validate_by_name=False):
    """只接受公开别名，沿用项目的额外字段拒绝和序列化约定。"""


class ReceiverVO(WireVO):
    name: Text32
    mobile: Text32
    full_address: Text512


class CreateOrderReqVO(WireVO):
    request_key: RequestKey
    spu_id: Id
    sku_id: Id
    spu_version: Version
    quantity: Quantity
    expected_unit_price_fen: AmountFen
    fulfillment_type: Fulfillment
    delivery_target: Text128 | None
    receiver: ReceiverVO | None

    @model_validator(mode="after")
    def check_purchase(self) -> Self:
        manual = self.fulfillment_type == "MANUAL"
        provided = self.delivery_target is not None, self.receiver is not None
        if provided != (manual, not manual):
            raise ValueError("delivery")
        if manual and self.quantity != 1:
            raise ValueError("quantity")
        if self.quantity * self.expected_unit_price_fen > 9_999_999_999:
            raise ValueError("amount")
        return self


class IdReqVO(WireVO):
    id: Id


class OrderActionReqVO(IdReqVO):
    version: Version


class CancelOrderReqVO(OrderActionReqVO):
    pay_version: Version


class ReleaseOrderReqVO(OrderActionReqVO):
    reason: Text256 = Field(description="解除订单领取的原因")


class ShipOrderReqVO(OrderActionReqVO):
    carrier: Text64
    tracking_no: Text64


class CompleteOrderReqVO(OrderActionReqVO):
    delivery_ref: Text64
    delivery_note: Text256


class MockPayReqVO(OrderActionReqVO):
    attempt_id: Id


class ApplyRefundReqVO(WireVO):
    order_id: Id
    version: Version
    apply_key: RequestKey
    reason: Text256


class RefundActionReqVO(IdReqVO):
    order_version: Version
    refund_version: Version


class ResumeRefundReqVO(RefundActionReqVO):
    pay_version: Version


class RetryRefundReqVO(ResumeRefundReqVO):
    pay_refund_version: Version


class ApproveRefundReqVO(ResumeRefundReqVO):
    decision: Literal["APPROVE"]
    review_note: Text256 | None
    reason_code: RefundReason
    evidence_ref: Text64 | None


class RejectRefundReqVO(RefundActionReqVO):
    decision: Literal["REJECT"]
    review_note: Text256


Review = Annotated[
    ApproveRefundReqVO | RejectRefundReqVO,
    Field(discriminator="decision"),
]


class ReviewRefundReqVO(RootModel[Review]):
    pass


# 先核原串精度，再交给公共范围类型收集两个同名参数并检查起止顺序。
TimeRange = Annotated[
    DateTimeRangeInput | None,
    BeforeValidator(
        TypeAdapter(tuple[Utc, Utc] | None).validate_python,
        json_schema_input_type=tuple[Utc, Utc] | None,
    ),
]


class PageReqVO(PageQuery, validate_by_name=False):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    order_no: RequestKey | None = None


class MemberOrderPageReqVO(PageReqVO):
    state: OrderState | None = None


class AdminOrderPageReqVO(MemberOrderPageReqVO):
    member_id: Id | None = None
    pay_order_id: Id | None = None
    fulfillment_type: Fulfillment | None = None
    create_time: TimeRange = None


class RefundPageReqVO(PageReqVO):
    biz_refund_no: RequestKey | None = None
    state: RefundState | None = None
    create_time: TimeRange = None


class CreateOrderRespVO(WireVO):
    id: Id
    order_no: RequestKey
    version: Version
    pay_order_id: Id
    amount_fen: AmountFen
    currency: Currency
    expires_at: Utc
    state: OrderState


class OrderSummaryVO(CreateOrderRespVO):
    product_name: Text128
    spec_text: Text512 | None
    fulfillment_type: Fulfillment
    quantity: Quantity
    unit_price_fen: AmountFen
    create_time: Utc
    pay_state: PayOrderState
    review_required: StrictBool
    refund_state: RefundState | None

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if self.amount_fen != self.quantity * self.unit_price_fen:
            raise ValueError("amount")
        manual = self.fulfillment_type == "MANUAL"
        if manual and (self.quantity != 1 or self.state == "SHIPPED"):
            raise ValueError("manual")
        return self


class AdminOrderSummaryVO(OrderSummaryVO):
    member_id: Id
    member_nickname: str | None
    claimed_by: Id | None
    claimed_by_name: str | None


class MemberOrderPageRespVO(WireVO):
    items: list[OrderSummaryVO]
    total: Count


class AdminOrderPageRespVO(WireVO):
    items: list[AdminOrderSummaryVO]
    total: Count


class ApplyRefundRespVO(WireVO):
    id: Id
    state: RefundState
    refund_version: Version
    order_version: Version


class MemberRefundVO(WireVO):
    model_config = ConfigDict(
        json_schema_extra={
            "if": {"properties": {"state": {"const": "REJECTED"}}},
            "then": {"properties": {"reviewNote": {"type": "string"}}},
            "else": {"properties": {"reviewNote": {"type": "null"}}},
        }
    )
    id: Id
    biz_refund_no: RequestKey
    state: RefundState
    reason: Text256
    amount_fen: AmountFen
    create_time: Utc
    reviewed_at: Utc | None
    review_note: Text256 | None
    pay_refund_state: PayRefundState | None
    refunded_at: Utc | None

    @model_validator(mode="after")
    def only_rejection_is_public(self) -> Self:
        if (self.state == "REJECTED") != (self.review_note is not None):
            raise ValueError("reviewNote")
        return self


class DeliveryVO(WireVO):
    delivery_target: Text128 | None
    receiver: ReceiverVO | None
    carrier: Text64 | None
    tracking_no: Text64 | None
    shipped_at: Utc | None
    auto_receive_at: Utc | None
    delivery_note: Text256 | None
    completed_at: Utc | None
    cancelled_at: Utc | None
    paid_at: Utc | None
    pay_version: Version
    can_cancel: StrictBool


class MemberOrderDetailRespVO(OrderSummaryVO, DeliveryVO):
    refunds: list[MemberRefundVO]
    can_pay: StrictBool
    can_receive: StrictBool
    can_apply_refund: StrictBool


class OrderLogVO(WireVO):
    order_version: Version
    action: Action
    from_state: OrderState | None
    to_state: OrderState
    actor_type: Actor
    actor_id: Id | None
    actor_name: str | None
    refund_id: Id | None
    event_no: ShortNumber | None
    occurred_at: Utc
    reason: Text256 | None


class AdminOrderDetailRespVO(AdminOrderSummaryVO, DeliveryVO):
    spu_id: Id
    sku_id: Id
    claimed_at: Utc | None
    delivery_ref: Text64 | None
    timeline: list[OrderLogVO]
    can_claim: StrictBool
    can_release: StrictBool
    can_ship: StrictBool
    can_complete: StrictBool


class RefundSummaryVO(ApplyRefundRespVO):
    biz_refund_no: RequestKey
    order_id: Id
    order_no: RequestKey
    order_state: OrderState
    member_id: Id
    member_nickname: str | None
    amount_fen: AmountFen
    currency: Currency
    create_time: Utc
    pay_state: PayOrderState
    review_required: StrictBool
    pay_refund_state: PayRefundState | None


class RefundPageRespVO(WireVO):
    items: list[RefundSummaryVO]
    total: Count


class RefundDetailRespVO(RefundSummaryVO):
    reason: Text256
    fulfillment_type: Fulfillment
    carrier: Text64 | None
    tracking_no: Text64 | None
    delivery_ref: Text64 | None
    completed_at: Utc | None
    pay_order_id: Id
    pay_version: Version
    paid_at: Utc
    pay_refund_id: Id | None
    pay_refund_version: Version | None
    reviewer_id: Id | None
    reviewed_at: Utc | None
    review_note: Text256 | None
    evidence_ref: Text64 | None
    reason_code: RefundReason | None
    refunded_at: Utc | None
    can_approve: StrictBool
    can_reject: StrictBool
    can_resume: StrictBool
    can_retry: StrictBool


# 仅约束交易事件 JSON，PayEvent 仍按整数 ID 和 datetime 核退款字段配对。
WireEventId = Annotated[
    EventId,
    BeforeValidator(TypeAdapter(Id).validate_python, json_schema_input_type=Id),
]


class TradePayEvent(PayEvent, validate_by_name=False):
    app_code: Literal["TRADE"]
    order_id: WireEventId
    member_id: WireEventId
    refund_id: WireEventId | None
    occurred_at: Annotated[
        UtcTime,
        BeforeValidator(TypeAdapter(Utc).validate_python, json_schema_input_type=Utc),
    ]


# 逐项绑定 URL 和类型，防止请求和样例一同错接到另一条路由。
ROUTES = {
    "/app-api/trade/order/create": (CreateOrderReqVO, CreateOrderRespVO),
    "/app-api/trade/order/page": (MemberOrderPageReqVO, MemberOrderPageRespVO),
    "/app-api/trade/order/get": (IdReqVO, MemberOrderDetailRespVO),
    "/app-api/trade/order/cancel": (CancelOrderReqVO, MemberOrderDetailRespVO),
    "/app-api/trade/order/receive": (OrderActionReqVO, MemberOrderDetailRespVO),
    "/app-api/trade/refund/apply": (ApplyRefundReqVO, ApplyRefundRespVO),
    "/admin-api/trade/order/page": (AdminOrderPageReqVO, AdminOrderPageRespVO),
    "/admin-api/trade/order/get": (IdReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/order/claim": (OrderActionReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/order/release": (ReleaseOrderReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/order/ship": (ShipOrderReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/order/complete": (CompleteOrderReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/order/cancel": (CancelOrderReqVO, AdminOrderDetailRespVO),
    "/admin-api/trade/refund/page": (RefundPageReqVO, RefundPageRespVO),
    "/admin-api/trade/refund/get": (IdReqVO, RefundDetailRespVO),
    "/admin-api/trade/refund/review": (ReviewRefundReqVO, RefundDetailRespVO),
    "/admin-api/trade/refund/resume": (ResumeRefundReqVO, RefundDetailRespVO),
    "/admin-api/trade/refund/retry": (RetryRefundReqVO, RefundDetailRespVO),
    "/admin-api/pay/order/mock-pay": (MockPayReqVO, PayOrderDetailRespVO),
}


def wire_schema():
    models = {TradePayEvent}
    for request, response in ROUTES.values():
        models.update((request, response))
    ordered = sorted(models, key=lambda cls: cls.__name__)
    _, schema = models_json_schema([(m, "validation") for m in ordered], by_alias=True)
    return schema


@pytest.mark.parametrize(
    "sample",
    [r for r in read("member") + read("admin") if r["path"].endswith("/page")],
    ids=lambda r: r["path"],
)
async def test_page_query_string(sample):
    path = sample["path"]
    request, _ = ROUTES[path]
    app = FastAPI()

    @app.get(path)
    async def page(req: Annotated[request, Query()]):
        return req.model_dump(mode="json", by_alias=True, exclude_none=True)

    values = sample["request"]
    query = urlencode(values, doseq=True)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        result = await client.get(f"{path}?{query}")
        assert result.status_code == 200 and result.json() == values
        for invalid in (
            "page=1",
            "pageSize=10",
            "page=0&pageSize=1",
            "page=1&pageSize=101",
        ):
            assert (await client.get(f"{path}?{invalid}")).status_code == 422
        if path.startswith("/admin-api/"):
            assert query.count("createTime=") == 2
            start, end = values["createTime"]
            for pair in (
                [end, start],
                [start],
                [start, end, end],
                [start, end + ".000"],
                [start, end + "+00:00"],
            ):
                bad = urlencode(values | {"createTime": pair}, doseq=True)
                assert (await client.get(f"{path}?{bad}")).status_code == 422


@pytest.mark.parametrize(
    ("state", "note", "invalid"),
    [
        ("REQUESTED", None, "内部备注"),
        ("APPROVED", None, "已验收"),
        ("SUCCESS", None, "已验收"),
        ("REJECTED", "未收到退货，请核实运单。", None),
        ("REJECTED", "未收到退货，请核实运单。", " "),
    ],
)
def test_member_refund_only_exposes_rejection(state, note, invalid):
    order = next(r for r in read("member") if r["path"].endswith("/get"))
    row = order["response"]["data"]["refunds"][0]
    row.update(state=state, reviewNote=note)
    if state != "SUCCESS":
        row.update(refundedAt=None, payRefundState=None)
    if state == "REQUESTED":
        row["reviewedAt"] = None
    assert MemberRefundVO.model_validate(row).to_response() == row
    with pytest.raises(ValidationError, match="reviewNote"):
        MemberRefundVO.model_validate(row | {"reviewNote": invalid})


def latest_refund_state(steps, transitions):
    """一条申请只走自己的转换。只有最近一笔驳回后，才能换新申请号。"""
    applications = {}
    latest = None
    for action, refund_id in steps:
        transition = transitions[action]
        if action == "APPLY":
            if refund_id in applications:
                raise ValueError("refundId")
            if latest is not None and applications[latest] != "REJECTED":
                raise ValueError("refundState")
            latest = refund_id
        elif refund_id != latest or applications[refund_id] != transition["from"]:
            raise ValueError("refundId or refundState")
        applications[refund_id] = transition["to"]
    return None if latest is None else applications[latest]


@pytest.mark.parametrize("case", read("edges")["refundTimelines"])
def test_refund_history_uses_application_ids(case):
    transitions = {e["event"]: e for e in read("states")["refund"]["transitions"]}
    steps = [(s["action"], s["refundId"]) for s in case["steps"]]
    if case["valid"]:
        assert latest_refund_state(steps, transitions) == case["refundState"]
    else:
        with pytest.raises(ValueError, match="refund"):
            latest_refund_state(steps, transitions)


def test_all_routes_and_wire_schema():
    seen = set()
    for side, prefix in (("member", "/app-api/"), ("admin", "/admin-api/")):
        for row in read(side):
            path = row["path"]
            assert path.startswith(prefix) and path not in seen
            seen.add(path)
            method = "GET" if path.endswith(("/page", "/get")) else "POST"
            assert row["method"] == method
            req, resp = ROUTES[path]
            assert (row["requestModel"], row["responseModel"]) == (
                req.__name__,
                resp.__name__,
            )
    assert seen == ROUTES.keys()
    assert read("schema") == wire_schema()


@pytest.mark.parametrize(
    "sample",
    read("admin") + read("member") + read("edges")["valid"],
    ids=lambda s: s["path"],
)
def test_full_wire_round_trip(sample):
    req, resp = ROUTES[sample["path"]]
    request = req.model_validate(sample["request"])
    encoded = request.model_dump(mode="json", by_alias=True, exclude_unset=True)
    assert encoded == sample["request"]
    response = Result[resp].model_validate(sample["response"])
    assert response.code == 0 and response.data is not None and response.error is None
    assert response.to_response() == sample["response"]
    # 用完整响应重建信封，不能由 Result 的缺省值遮住漏键。
    assert sample["response"].keys() == {"code", "message", "data", "error"}
    if sample["path"].endswith("/page"):
        assert response.data.total >= len(response.data.items)
    if isinstance(request, CreateOrderReqVO):
        assert response.data.order_no == request.request_key
        total = request.quantity * request.expected_unit_price_fen
        assert response.data.amount_fen == total
    if isinstance(response.data, AdminOrderDetailRespVO):
        detail = response.data
        states = read("states")
        orders = {(e["from"], e["event"]): e for e in states["order"]["transitions"]}
        refunds = {e["event"]: e for e in states["refund"]["transitions"]}
        current = None
        applications = []
        for version, entry in enumerate(detail.timeline, 1):
            action = entry.action
            assert entry.order_version == version and entry.from_state == current
            assert (entry.event_no is not None) == (entry.actor_type == "PAY_NOTICE")
            assert (entry.refund_id is not None) == (action in refunds)
            if action in refunds:
                assert entry.actor_type in refunds[action]["actors"]
                if action == "APPROVE":
                    assert entry.reason is None
                applications.append((action, entry.refund_id))
            if action not in refunds or action == "REFUNDED":
                step = orders[current, action]
                assert entry.actor_type in step["actors"]
                current = step["to"]
            assert current == entry.to_state
        assert len(detail.timeline) == detail.version and current == detail.state
        assert latest_refund_state(applications, refunds) == detail.refund_state
        if detail.state != "FULFILLING":
            assert detail.receiver is None and detail.delivery_target is None
    if isinstance(response.data, RefundDetailRespVO):
        refund = response.data
        if refund.state == "APPROVED" and refund.order_state in {
            "SHIPPED",
            "COMPLETED",
        }:
            assert refund.evidence_ref
        if refund.can_retry:
            assert (refund.state, refund.pay_state, refund.pay_refund_state) == (
                "APPROVED",
                "PAID",
                "FAILED",
            )
            assert not refund.review_required and refund.pay_refund_version is not None


@pytest.mark.parametrize(
    "case",
    read("edges")["invalidRequests"],
    ids=lambda c: c["field"],
)
def test_reject_malformed_requests(case):
    request, _ = ROUTES[case["path"]]
    with pytest.raises(ValidationError) as exc:
        request.model_validate(case["request"])
    assert case["field"] in str(exc.value)


@pytest.mark.parametrize("case", read("edges")["invalidDomains"])
def test_identical_cancel_bodies_do_not_grant_cross_domain_access(case):
    path = case["path"]
    req, _ = ROUTES[path]
    req.model_validate(case["request"])
    # 两端取消的正文形状完全相同，必须按当前身份域选择接口集合。
    allowed = {row["path"] for row in read(case["domain"])}
    assert path not in allowed
    assert case["error"] == "ACCESS_DENIED"


def test_required_fields_and_boundaries():
    for route in read("member") + read("admin"):
        req, resp = ROUTES[route["path"]]
        body = route["request"]
        for key in body:
            if route["path"].endswith("/page") and key not in {"page", "pageSize"}:
                continue
            with pytest.raises(ValidationError):
                req.model_validate({k: v for k, v in body.items() if k != key})
        data = route["response"]["data"]
        for key in data:
            with pytest.raises(ValidationError):
                resp.model_validate({k: v for k, v in data.items() if k != key})

    create = next(row for row in read("member") if row["path"].endswith("/create"))
    for changes in (
        {"quantity": 0},
        {"quantity": 100},
        {"quantity": True},
        {"quantity": 1.0},
        {"spuId": 10},
        {"skuId": "01"},
        {"skuId": "9223372036854775808"},
        {"spuVersion": False},
        {"requestKey": "a" * 32},
        {"requestKey": "F" * 31},
        {"expectedUnitPriceFen": 0.5},
        {"receiver": None},
        {"appCode": "DEMO"},
        {"receiver": {"name": "示例", "mobile": "00000000000"}},
    ):
        with pytest.raises(ValidationError):
            CreateOrderReqVO.model_validate(create["request"] | changes)
    for changes in (
        {"state": "OPEN"},
        {"expiresAt": "2026-02-30T01:02:03"},
        {"expiresAt": "2026-12-22T10:15:00Z"},
        {"amountFen": 0},
        {"currency": "USD"},
        {"id": "0"},
    ):
        with pytest.raises(ValidationError):
            CreateOrderRespVO.model_validate(create["response"]["data"] | changes)
    for size in (0, 101):
        with pytest.raises(ValidationError):
            MemberOrderPageReqVO.model_validate({"page": 1, "pageSize": size})


def check_replay(original, current, owner_id, member_id):
    """只比对按全局业务键命中的两份已校验请求，不依赖当前价格或履约进度。"""
    if owner_id != member_id:
        raise ValueError("NOT_FOUND")
    if original != current:
        raise ValueError("KEY_CONFLICT")


@pytest.mark.parametrize("case", read("edges")["invalidReplays"])
def test_same_key_requires_same_member_and_entire_intent(case):
    path = case["path"]
    req, _ = ROUTES[path]
    original = next(row["request"] for row in read("member") if row["path"] == path)
    key = "requestKey" if req is CreateOrderReqVO else "applyKey"
    assert original[key] == case["request"][key]
    saved = req.model_validate(original)
    changed = req.model_validate(case["request"])
    replay = req.model_validate(dict(reversed(original.items())))
    check_replay(saved, replay, "91", "91")
    with pytest.raises(ValueError, match="^NOT_FOUND$"):
        check_replay(saved, replay, "91", "92")
    with pytest.raises(ValueError, match="^KEY_CONFLICT$"):
        check_replay(saved, changed, "91", "91")
    assert case["error"] == "KEY_CONFLICT"


def test_trade_event_rejects_non_wire_ids_and_times():
    paid, refunded = read("events")
    for field in ("orderId", "memberId", "refundId"):
        with pytest.raises(ValidationError, match=field):
            invalid = refunded | {field: int(refunded[field])}
            TradePayEvent.model_validate_json(json.dumps(invalid))
    for suffix in (".000", ".123456", "Z", "+00:00", "-08:00"):
        with pytest.raises(ValidationError, match="occurredAt"):
            TradePayEvent.model_validate_json(
                json.dumps(paid | {"occurredAt": paid["occurredAt"] + suffix})
            )


def test_mock_receipt_identifies_the_marked_attempt():
    mock = next(r for r in read("admin") if r["path"].endswith("/mock-pay"))
    payment = mock["response"]["data"]
    (attempt,) = payment["attempts"]
    (receipt,) = payment["receipts"]
    assert attempt["product"] == receipt["provider"] == "MOCK"
    assert payment["id"] == mock["request"]["id"]
    assert mock["request"]["attemptId"] == attempt["id"] == receipt["attemptId"]
    assert receipt["tradeNo"] == "M" + attempt["id"]
    assert re.fullmatch(r"[0-9A-F]{32}", attempt["outTradeNo"])


def test_event_shape_and_original_facts():
    member = {row["path"]: row for row in read("member")}
    order = member["/app-api/trade/order/create"]["response"]["data"]
    apply = member["/app-api/trade/refund/apply"]["request"]
    mock = next(row for row in read("admin") if row["path"].endswith("/mock-pay"))
    payment = mock["response"]["data"]
    events = read("events")
    assert [item["type"] for item in events] == ["PAID", "REFUNDED"]
    assert events[0]["eventNo"] != events[1]["eventNo"]
    assert events[1]["bizRefundNo"] == apply["applyKey"]
    application = member["/app-api/trade/refund/apply"]["response"]["data"]
    assert events[1]["refundId"] != application["id"]
    for event in events:
        parsed = TradePayEvent.model_validate(event)
        assert parsed.model_dump(mode="json") == event
        assert type(parsed.order_id) is int and type(parsed.member_id) is int
        assert isinstance(parsed.occurred_at, datetime)
        if event["type"] == "REFUNDED":
            assert type(parsed.refund_id) is int
        assert event["orderId"] == order["payOrderId"] == payment["id"]
        assert event["memberId"] == payment["memberId"]
        assert event["bizNo"] == order["orderNo"] == payment["bizNo"]
        assert event["amountFen"] == order["amountFen"] == payment["amountFen"]
        for changes in (
            {"appCode": "DEMO"},
            {"refundId": "1" if event["type"] == "PAID" else None},
        ):
            with pytest.raises(ValidationError):
                TradePayEvent.model_validate(event | changes)
