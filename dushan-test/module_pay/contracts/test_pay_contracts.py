import inspect
import json
import re
from importlib import import_module
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError
from pydantic.alias_generators import to_snake
from pydantic.json_schema import models_json_schema

from framework.common.enums import StatusEnum
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_web.public import Result
from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.api.order.pay_order_api import PayOrderApi
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_pay.channel.contract import (
    Acceptance,
    NotifyRequest,
    PayChannel,
    PayFactReceiver,
    PaymentFact,
    PaymentRequest,
    RefundFact,
    RefundRequest,
    SubmitResult,
)
from module_pay.config.credential_validator import CredentialValidator
from module_pay.controller.admin.demo_order.vo.pay_demo_order_create_req_vo import (
    PayDemoOrderCreateReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_refund_req_vo import (
    PayDemoOrderRefundReqVO,
)
from module_pay.controller.app.order.vo.pay_order_resp_vo import PayOrderRespVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.controller.app.order.vo.pay_submit_resp_vo import PaySubmitRespVO
from module_pay.controller.app.refund.vo.pay_refund_resp_vo import PayRefundRespVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants
from module_pay.definitions.constants.pay_permissions import PayPermissions
from module_pay.definitions.constants.pay_types import AppCode, Code
from module_pay.spi.notice.pay_event import PayEvent
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parent


def read(name):
    return json.loads((ROOT / (name + ".json")).read_text("utf-8"))


MODELS = read("models")


def resolve(name):
    if "[" in name:
        outer, inner = name[:-1].split("[")
        return resolve(outer)[resolve(inner)]
    return getattr(import_module(MODELS[name]), name)


def test_all_endpoint_examples_and_wire_schema():
    models = {
        PayOrderRespDTO,
        PayRefundRespDTO,
        PaymentRequest,
        PaymentFact,
        RefundRequest,
        RefundFact,
        SubmitResult,
        NotifyRequest,
        PayEvent,
    }
    seen = set()
    permissions = set()
    for side, count in (("admin", 27), ("member", 6)):
        routes = read(side)
        assert len(routes) == count
        for route in routes:
            path = route["path"]
            assert path not in seen
            seen.add(path)
            _, prefix, module, resource, verb = path.split("/")
            assert module == "pay"
            assert prefix == ("admin-api" if side == "admin" else "app-api")
            assert route["method"] == (
                "GET"
                if verb in ("get", "page")
                else "PUT"
                if verb in ("update", "update-status")
                else "POST"
            )
            request = resolve(route["requestModel"])
            response = resolve(route["responseModel"])
            models.update((request, response))
            request.model_validate(route["request"])
            if path == "/admin-api/pay/order/mock-pay":
                trade = ROOT.parents[1] / "module_trade/contracts"
                assert route == next(
                    row
                    for row in json.loads((trade / "admin.json").read_bytes())
                    if row["path"] == path
                )
            if route["responseModel"] == "PayOrderDetailRespVO":
                for receipt in route["response"]["data"]["receipts"]:
                    if receipt["provider"] == "MOCK":
                        assert receipt["tradeNo"] == "M" + receipt["attemptId"]
            assert {field.alias for field in request.model_fields.values()} == route[
                "request"
            ].keys()
            parsed = Result[response].model_validate(route["response"])
            assert parsed.data is not None and parsed.to_response() == route["response"]
            required = set()
            if side == "admin":
                required.add(f"pay:{resource}:query")
                if (resource, verb) == ("demo-order", "refund"):
                    required.update({"pay:refund:query", "pay:refund:create"})
                elif route["method"] != "GET":
                    required.add(f"pay:{resource}:{verb}")
                if resource == "channel" and verb in ("create", "update"):
                    required.add("pay:app:query")
                if resource == "refund" and verb == "create":
                    required.add("pay:order:query")
            assert set(route["permissions"]) == required
            permissions.update(required)
    assert permissions == {v for k, v in PayPermissions.__dict__.items() if k.isupper()}
    assert permissions == {row["permission"] for row in read("menus") if row["kind"] == "action"}
    _, schema = models_json_schema(
        [(m, "validation") for m in sorted(models, key=lambda m: m.__name__)], by_alias=True
    )
    assert schema == read("schema")


def test_four_actions_and_no_leaked_payload():
    vectors = read("actions")
    assert {v["action"] for v in vectors["valid"]} == {"QR", "URL", "MOCK", "NONE"}
    for item in vectors["valid"]:
        data = PaySubmitRespVO.model_validate(item)
        assert data.to_response() == item
        assert "payload" not in repr(data)
        with pytest.raises(ValidationError):
            PaySubmitRespVO.model_validate({k: v for k, v in item.items() if k != "payload"})
    for item in vectors["invalid"]:
        with pytest.raises(ValidationError):
            PaySubmitRespVO.model_validate(item)


def test_request_boundaries_and_state_snapshots():
    edges = read("edges")
    sample = read("member")[2]["request"]
    demo = next(
        row["request"] for row in read("admin") if row["path"].endswith("/demo-order/create")
    )
    for value in edges["validAmounts"]:
        assert (
            PayDemoOrderCreateReqVO.model_validate(dict(demo, amountFen=value)).amount_fen == value
        )
    for value in edges["invalidAmounts"]:
        with pytest.raises(ValidationError):
            PayDemoOrderCreateReqVO.model_validate(dict(demo, amountFen=value))
    for value in edges["validIds"]:
        assert PaySubmitReqVO.model_validate(dict(sample, orderId=value)).order_id == int(value)
    for value in edges["invalidIds"]:
        with pytest.raises(ValidationError):
            PaySubmitReqVO.model_validate(dict(sample, orderId=value))
    for changes in (
        dict(memberId="2"),
        dict(amountFen=1),
        dict(product="WAP"),
        dict(version=True),
        dict(version=1.0),
        dict(requestKey="a" * 32),
        dict(requestKey="A" * 31),
        dict(order_id="1"),
    ):
        with pytest.raises(ValidationError):
            PaySubmitReqVO.model_validate(dict(sample, **changes))
    with pytest.raises(ValidationError):
        PayDemoOrderRefundReqVO.model_validate(
            dict(id="1", version=1, bizRefundNo="F" * 32, reasonCode="ORDER_ERROR")
        )
    order = edges["unknown"]["data"]
    for value in edges["validTimes"]:
        PayOrderRespVO.model_validate(dict(order, expiresAt=value))
    for value in edges["invalidTimes"]:
        with pytest.raises(ValidationError):
            PayOrderRespVO.model_validate(dict(order, expiresAt=value))
    for key in ("unknown", "closing"):
        assert not Result[PayOrderRespVO].model_validate(edges[key]).data.can_submit
    assert Result[PayPageRespVO[PayOrderRespVO]].model_validate(edges["emptyPage"]).data.items == []
    assert Result[PayRefundRespVO].model_validate(edges["refundPending"]).data.refunded_at is None
    with pytest.raises(ValidationError):
        PayOrderRespVO.model_validate(dict(order, attemptId=None))
    with pytest.raises(ValidationError):
        PayOrderRespVO.model_validate(dict(order, canSubmit=True, products=["MOCK"]))
    with pytest.raises(ValidationError):
        PayOrderRespVO.model_validate({k: v for k, v in order.items() if k != "paidAt"})


def test_events_and_protocol_signatures():
    assert set(get_args(AppCode)) == {"DEMO", "TRADE"}
    trade = ROOT.parents[1] / "module_trade/contracts"
    interfaces = json.loads((trade / "interfaces.json").read_bytes())
    for model in (PayOrderRespDTO, PayRefundRespDTO, PayEvent):
        assert list(model.model_fields) == list(interfaces[model.__name__])
        assert model.model_config["frozen"]
    for event in read("events") + json.loads((trade / "events.json").read_bytes()):
        value = PayEvent.model_validate(event)
        assert value.model_dump(mode="json") == event
        with pytest.raises(ValidationError):
            PayEvent.model_validate(dict(event, appCode="UNKNOWN"))
        with pytest.raises(ValidationError):
            value.amount_fen = 0
        with pytest.raises(ValidationError):
            PayEvent.model_validate(dict(event, refundId=1 if value.refund_id is None else None))
    for protocol in (
        PayOrderApi,
        PayRefundApi,
        PayNoticeHandler,
        PayChannel,
        PayFactReceiver,
        CredentialValidator,
    ):
        names = read("interfaces")[protocol.__name__]
        if protocol in (PayOrderApi, PayRefundApi, PayNoticeHandler):
            assert names == {
                method: list(spec["params"])
                for method, spec in interfaces[protocol.__name__].items()
                if method != "app_code"
            }
        assert {
            name: list(inspect.signature(method).parameters)[1:]
            for name, method in protocol.__dict__.items()
            if not name.startswith("_") and inspect.iscoroutinefunction(method)
        } == names
    data = read("channel")
    assert list(get_args(Acceptance)) == data["acceptance"]
    request = PaymentRequest.model_validate(data["payment"])
    assert request.binding.provider == "MOCK"
    assert re.fullmatch("[0-9A-F]{32}", request.out_trade_no)
    assert all(row["out_trade_no"] == request.out_trade_no for row in data["paymentFacts"])
    assert {row["trade_no"] for row in data["paymentFacts"]} == {None, f"M{request.attempt_id}"}
    assert (
        data["refund"]["trade_no"]
        == data["refundFact"]["trade_no"]
        == f"M{data['payment']['attempt_id']}"
    )
    RefundRequest.model_validate(data["refund"])
    with pytest.raises(ValidationError):
        RefundRequest.model_validate(dict(data["refund"], amount_fen=1))
    SubmitResult.model_validate(data["submit"])
    assert {PaymentFact.model_validate(row).result for row in data["paymentFacts"]} == set(
        read("states")["ChannelResult"]
    )
    RefundFact.model_validate(data["refundFact"])
    with pytest.raises(ValidationError):
        RefundFact.model_validate(dict(data["refundFact"], original_amount_fen=None))
    with pytest.raises(ValidationError):
        PaymentFact.model_validate(dict(data["paymentFacts"][1], trade_no=None))


def test_notify_preserves_only_original_bytes_and_hides_sensitive_inputs():
    data = read("channel")
    marker = "PRIVATE_TEST_VALUE"
    headers = ((b"x-id", b"1"), (b"x-id", b"2"))
    request = dict(binding=data["payment"]["binding"], kind="PAYMENT", headers=headers)
    notification = NotifyRequest(**request, body=marker.encode())
    assert notification.headers == headers and notification.body == marker.encode()
    assert not {"body", "headers"}.intersection(notification.model_dump())
    assert marker not in repr(notification)
    with pytest.raises(ValidationError) as error:
        NotifyRequest(**request, body=marker)
    assert marker not in str(error.value)
    submit = data["submit"]
    with pytest.raises(ValidationError) as error:
        SubmitResult.model_validate(
            dict(submit, payment_action=dict(submit["payment_action"], payload=marker))
        )
    assert marker not in str(error.value)


def test_states_and_bilingual_errors():
    for name, options in read("states").items():
        if name == "TransactionOutcome":
            enum = TransactionOutcome
        elif name == "Status":
            enum = StatusEnum
        else:
            enum = getattr(
                import_module(f"module_pay.definitions.enums.{to_snake(name)}_enum"), name
            )
        assert {item.value for item in enum} == set(options)
    errors = read("errors")
    assert set(get_args(Code)) == {error["name"] for error in errors}
    assert [entry["code"] for entry in errors] == [
        1_006_000_000 + group * 1000 + item
        for group, size in enumerate([4, 5, 6, 4, 4, 3], 1)
        for item in range(size)
    ]
    assert {x["name"] for x in errors} == {n for n in ErrorCodeConstants.__dict__ if n.isupper()}
    for locale, key in (("zh-CN", "zhCN"), ("en-US", "enUS")):
        messages = json.loads(
            (
                ROOT.parents[2] / "dushan-backend/module_pay/definitions/i18n" / (locale + ".json")
            ).read_text("utf-8")
        )["pay"]["error"]
        for entry in errors:
            error = ErrorCodeConstants.__dict__[entry["name"]]
            assert (error.code, error.message_key, error.description) == (
                entry["code"],
                entry["messageKey"],
                entry["zhCN"],
            )
            assert messages[error.message_key.split(".")[-1]] == entry[key]
    for vector in read("edges")["errors"]:
        response = Result.model_validate(vector["response"])
        expected = (
            GlobalErrorCodeConstants.FORBIDDEN
            if vector["name"] == "ACCESS_DENIED"
            else ErrorCodeConstants.__dict__[vector["name"]]
        )
        assert response.code == expected.code and response.data is None and response.error is None
