from types import SimpleNamespace
from uuid import uuid4

import pytest
from approval_fixture import A, B, C, D, F, rule
from pydantic import ValidationError

from framework.common.exception import ServiceException
from framework.starter_security.public import SecurityException, SecurityRealm
from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ApproveReqVO,
    DonePageReqVO,
    MinePageReqVO,
    RejectReqVO,
    RuleVO,
    TerminateReqVO,
)
from module_crm.service.bpm.bpm_access_service_impl import BpmAccessServiceImpl
from module_crm.service.bpm.bpm_rule_service_impl import BpmRuleServiceImpl


@pytest.mark.parametrize("key", list(rule(1)))
def test_full_replacement(key):
    data = rule(1)
    del data[key]
    with pytest.raises(ValidationError):
        RuleVO.model_validate(data)


@pytest.mark.parametrize(
    "change",
    [
        {"version": False},
        {"version": 0},
        {"enabled": 1},
        {"enabled": "true"},
        {"bizType": "OTHER"},
        {"first_user_ids": [B]},
        {"amountFen": 1},
        {"ccUserIds": None},
        *({"thresholdFen": n} for n in (0, -1, True, 1.5, "100", 10_000_000_000)),
        *(
            {"firstUserIds": [uid]}
            for uid in (0, 1, True, "", "0", "001", "-1", "1.1", "9223372036854775808")
        ),
        *(
            {key: list(map(str, range(1, 102)))}
            for key in ("firstUserIds", "secondUserIds", "ccUserIds")
        ),
    ],
)
def test_rule_input(change):
    with pytest.raises(ValidationError):
        RuleVO.model_validate({**rule(1), **change})


@pytest.mark.parametrize(
    "change",
    [
        {"firstUserIds": []},
        {"secondUserIds": []},
        {"thresholdFen": None},
        {"secondUserIds": [B]},
        {"firstUserIds": [B, B]},
        {"ccUserIds": [F, F]},
        {"ccUserIds": [D]},
        {"ccUserIds": [C]},
        {"enabled": False, "firstUserIds": []},
    ],
)
def test_invalid_combinations(change):
    with pytest.raises(ServiceException):
        BpmRuleServiceImpl._validate(RuleVO.model_validate({**rule(1), **change}))


def test_explicit_empty_and_limits():
    initial = rule(
        1, enabled=False, firstUserIds=[], thresholdFen=None, secondUserIds=[], ccUserIds=[]
    )
    for values in (
        initial,
        rule(1, firstUserIds=[B], thresholdFen=None, secondUserIds=[], ccUserIds=[]),
        rule(1, thresholdFen=9_999_999_999, firstUserIds=list(map(str, range(1, 101)))),
    ):
        obj = RuleVO.model_validate(values)
        BpmRuleServiceImpl._validate(obj)
        assert obj.to_response() == values
    assert ApproveReqVO.model_validate({"taskId": A, "opinion": None}).opinion is None
    assert RejectReqVO.model_validate({"taskId": B, "opinion": " 拒绝 "}).opinion == "拒绝"
    assert MinePageReqVO.model_validate({"requestId": str(uuid4())}).page == 1


@pytest.mark.parametrize(
    "vo,fields",
    [
        (ApproveReqVO, {"taskId": A}),
        (ApproveReqVO, {"taskId": 1, "opinion": None}),
        (ApproveReqVO, {"taskId": A, "opinion": None, "instanceId": A}),
        (ApproveReqVO, {"taskId": A, "opinion": "ok", "attachments": []}),
        (RejectReqVO, {"taskId": A, "opinion": None}),
        (RejectReqVO, {"taskId": A, "opinion": "  "}),
        (RejectReqVO, {"taskId": A, "opinion": "a" * 501}),
        (TerminateReqVO, {"instanceId": A, "reason": "  "}),
        (TerminateReqVO, {"instanceId": A, "reason": "x" * 501}),
        (MinePageReqVO, {"requestId": str(uuid4()).upper()}),
        (MinePageReqVO, {"requestId": "00000000-0000-0000-0000-000000000000"}),
        (MinePageReqVO, {"starterId": A}),
        (MinePageReqVO, {"status": ""}),
        (MinePageReqVO, {"entryNo": ""}),
        (MinePageReqVO, {"entryNo": "123%"}),
        (MinePageReqVO, {"pageSize": 0}),
        (MinePageReqVO, {"page_size": 1}),
        (MinePageReqVO, {"fetchAll": True}),
        (DonePageReqVO, {"taskStatus": "CANCELLED"}),
    ],
)
def test_reject_tampering(vo, fields):
    with pytest.raises(ValidationError):
        vo.model_validate(fields)


@pytest.mark.parametrize(
    ("domain", "realm"), [("member", SecurityRealm.ACCOUNT), ("admin", SecurityRealm.CLIENT)]
)
def test_foreign_identity(domain, realm):
    access = BpmAccessServiceImpl()
    access.security = SimpleNamespace(
        require=lambda: SimpleNamespace(domain=domain, realm=realm, account_id=A)
    )
    with pytest.raises(SecurityException):
        access.account()
