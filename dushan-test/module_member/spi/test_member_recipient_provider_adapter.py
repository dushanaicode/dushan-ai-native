from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import StatusEnum
from framework.starter_di.core.binding_contract import BindingContract
from framework.starter_di.decorators.di_component_metadata import DiComponentMetadata
from framework.starter_di.public import ApplicationContext
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.spi.member.member_recipient_provider_adapter import (
    MemberRecipientProviderAdapter,
)
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider

pytestmark = pytest.mark.unit


def test_adapter_conforms_to_protocol_and_registers_interface():
    """适配器实现 MemberRecipientProvider 协议并绑定到对应接口。"""
    adapter = MemberRecipientProviderAdapter()
    assert isinstance(adapter, MemberRecipientProvider)
    BindingContract.validate_implementation(MemberRecipientProvider, MemberRecipientProviderAdapter)
    metadata = vars(MemberRecipientProviderAdapter).get(DiComponentMetadata.ATTRIBUTE)
    assert metadata is not None
    assert metadata.interface is MemberRecipientProvider


async def test_get_recipients_by_ids_returns_empty_without_querying_mapper():
    """空编号集合直接返回空列表，不发起数据库查询。"""
    adapter = MemberRecipientProviderAdapter()
    adapter.member_user_mapper = SimpleNamespace(select_by_ids=AsyncMock())

    assert await adapter.get_recipients_by_ids([]) == []
    assert await adapter.get_recipients_by_ids(set()) == []
    adapter.member_user_mapper.select_by_ids.assert_not_awaited()


async def test_get_recipients_by_ids_maps_member_entities_to_dtos():
    """批量查询将 MemberUserDO 投影为 MemberRecipientDTO，保留可空字段原值。"""
    users = [
        MemberUserDO(
            id=101,
            username="member_a",
            nickname="会员甲",
            mobile="13312341234",
            email="member-a@example.com",
            status=StatusEnum.ENABLE.code,
        ),
        MemberUserDO(
            id=102,
            username=None,
            nickname=None,
            mobile=None,
            email=None,
            status=StatusEnum.DISABLE.code,
        ),
    ]
    adapter = MemberRecipientProviderAdapter()
    adapter.member_user_mapper = SimpleNamespace(select_by_ids=AsyncMock(return_value=users))

    recipients = await adapter.get_recipients_by_ids([101, 102, 999])

    adapter.member_user_mapper.select_by_ids.assert_awaited_once_with([101, 102, 999])
    assert recipients == [
        MemberRecipientDTO(
            id=101,
            username="member_a",
            nickname="会员甲",
            mobile="13312341234",
            email="member-a@example.com",
            status=StatusEnum.ENABLE.code,
        ),
        MemberRecipientDTO(
            id=102,
            username=None,
            nickname=None,
            mobile=None,
            email=None,
            status=StatusEnum.DISABLE.code,
        ),
    ]


async def test_optional_container_resolution_for_member_recipient_provider(monkeypatch):
    """未启用会员模块时容器返回 None，启用后可按协议接口解析并调用适配器。"""
    application = SimpleNamespace(container=SimpleNamespace(get_optional=lambda _: None))
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    assert ApplicationContext.current().container.get_optional(MemberRecipientProvider) is None

    adapter = MemberRecipientProviderAdapter()
    adapter.member_user_mapper = SimpleNamespace(
        select_by_ids=AsyncMock(
            return_value=[
                MemberUserDO(
                    id=201,
                    username="member_b",
                    nickname="会员乙",
                    mobile="13800138000",
                    email="member-b@example.com",
                    status=StatusEnum.ENABLE.code,
                )
            ]
        )
    )
    application.container = SimpleNamespace(
        get_optional=lambda iface: adapter if iface is MemberRecipientProvider else None
    )

    provider = ApplicationContext.current().container.get_optional(MemberRecipientProvider)
    assert provider is adapter
    result = await provider.get_recipients_by_ids([201])
    assert len(result) == 1
    assert result[0].id == 201
    assert result[0].nickname == "会员乙"
