import pytest
from fastapi.openapi.utils import get_openapi
from fastapi.routing import _iter_routes_with_context
from pydantic import ValidationError

from framework.starter_ai.public import Decision
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RoutePolicy
from module_ai.controller.admin.admin_router import admin_router
from module_ai.controller.admin.chat.vo.approve_req_vo import ApproveReqVO
from module_ai.controller.admin.chat.vo.chat_send_req_vo import ChatSendReqVO
from module_ai.controller.admin.chat.vo.reject_req_vo import RejectReqVO


def test_auth_and_openapi():
    for _, route in _iter_routes_with_context(admin_router.routes):
        if route.path.startswith(("/admin-api/ai/chat/", "/admin-api/ai/usage/")):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
            assert (
                policy.realm == SecurityRealm.ACCOUNT
                and policy.domain == "admin"
                and policy.permission_mode == "all"
            )
            area, name = route.path.removeprefix("/admin-api/ai/").split("/")
            expected = [f"ai:{area}:query"]
            if name in {"create", "stream", "reject", "confirm"}:
                expected.append("ai:chat:send")
            if name in {"confirm", "delete"}:
                expected.append("ai:chat:" + name)
            assert tuple(expected) == policy.permissions
    paths = get_openapi(title="AI", version="1", routes=admin_router.routes)["paths"]
    assert len(paths) == 24
    assert (
        "text/event-stream"
        in paths["/admin-api/ai/chat/stream"]["post"]["responses"]["200"]["content"]
    )


@pytest.mark.parametrize("text", ["", "   ", "\t\n", "\u3000", "x" * 4001])
def test_text_required(text):
    with pytest.raises(ValidationError):
        ChatSendReqVO(conversation_id="1", request_id="a" * 32, text=text)


def test_preserve_question_and_idempotency_key():
    text = "  你好\n"
    request = ChatSendReqVO.model_validate(dict(conversationId="1", requestId="1" * 32, text=text))
    assert request.text == text
    with pytest.raises(ValidationError):
        ChatSendReqVO(conversation_id="1", request_id="C" * 32, text=text)


@pytest.mark.parametrize("model,value", [(ApproveReqVO, "approve"), (RejectReqVO, "reject")])
def test_decision(model, value):
    body = dict(id="12", argumentHash="b" * 64, decision=value)
    request = model.model_validate(body)
    assert Decision.model_validate(request, from_attributes=True).id == 12
    for change in (
        {"body": {}},
        {"decision": "approve" if value == "reject" else "reject"},
        {"id": 12},
        {"argumentHash": "b" * 63},
    ):
        with pytest.raises(ValidationError):
            model.model_validate(dict(body, **change))
