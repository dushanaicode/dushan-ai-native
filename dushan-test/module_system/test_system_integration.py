from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_web.routing.route_policy import RoutePolicy
from module_system.service.notification.bo.notice_message_create_bo import NoticeMessageCreateBO

pytestmark = pytest.mark.asyncio(loop_scope="module")


async def test_job_workload_and_persistent_delivery_claim(admin_client, system_app):
    from datetime import datetime, timedelta, timezone

    from framework.starter_job.definitions.enums.job_trigger_kind import JobTriggerKind
    from framework.starter_job.model.job_context import JobContext
    from framework.starter_mq.exception.message_result_unknown import MessageResultUnknown
    from module_system.dal.dataobject.announcement.announcement_do import (
        AnnouncementDO,
    )
    from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
    from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
    from module_system.dal.mapper.announcement.announcement_mapper import (
        AnnouncementMapper,
    )
    from module_system.dal.mapper.mail.mail_log_mapper import MailLogMapper
    from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
    from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
    from module_system.framework.notification.delivery.delivery_definite_failure import (
        DeliveryDefiniteFailure,
    )
    from module_system.job.announcement.announcement_publish_job import AnnouncementPublishJob
    from module_system.job.system_job_parameters import SystemJobParameters
    from module_system.service.notification.notification_delivery_service import (
        NotificationDeliveryService,
    )
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        security = application.container.get(SecurityService)
        mapper = application.container.get(AnnouncementMapper)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            announcement = await mapper.insert(
                AnnouncementDO(
                    title="Scheduled" + uuid4().hex,
                    content="Test",
                    status=1,
                    category=1,
                    publisher="test",
                    publish_time=now - timedelta(minutes=1),
                )
            )
            future = await mapper.insert(
                AnnouncementDO(
                    title="Future" + uuid4().hex,
                    content="Test",
                    status=1,
                    category=1,
                    publisher="test",
                    publish_time=now + timedelta(days=1),
                )
            )
            unscheduled = await mapper.insert(
                AnnouncementDO(
                    title="Unscheduled" + uuid4().hex,
                    content="Test",
                    status=1,
                    category=1,
                    publisher="test",
                )
            )
            log = await application.container.get(MailLogMapper).insert(
                MailLogDO(
                    user_type=2,
                    to_mail="receiver@example.com",
                    account_id=1,
                    from_mail="sender@example.com",
                    template_id=1,
                    template_code="test",
                    template_title="Test",
                    template_content="Test",
                    template_params={},
                )
            )
        context = JobContext(
            job_id="1",
            handler_key="system.announcement.publish",
            request_id=uuid4().hex,
            attempt=1,
            trigger=JobTriggerKind.MANUAL,
            scheduled_at=datetime.now(timezone.utc),
        )
        async with application.container.get(SystemWorkloadService).scope(
            "system.announcement.publish"
        ):
            await application.container.get(AnnouncementPublishJob).execute(
                SystemJobParameters(), context
            )
            assert (await mapper.select_by_id(announcement.id)).status == 2
            assert (await mapper.select_by_id(future.id)).status == 1
            assert (await mapper.select_by_id(unscheduled.id)).status == 1
            messages = application.container.get(NoticeMessageMapper)
            count = await messages.count(NoticeMessageDO.notice_title == announcement.title)
            assert count > 0
            await application.container.get(AnnouncementPublishJob).execute(
                SystemJobParameters(), context
            )
            assert await messages.count(NoticeMessageDO.notice_title == announcement.title) == count
        async with application.container.get(SystemWorkloadService).scope("system.mail.send"):
            delivery = application.container.get(NotificationDeliveryService)
            calls = []

            def result_values(identifier):
                """映射真实回执为邮件终态。"""
                return {
                    "send_status": MailSendStatusEnum.SUCCESS.code,
                    "send_message_id": identifier,
                }

            async def send(on_request_started):
                """验证认领及请求开始后的重复投递均被持久状态拒绝。"""
                calls.append(log.id)
                with pytest.raises(DeliveryDefiniteFailure):
                    await delivery.execute("mail", log.id, send=send, result_values=result_values)
                await on_request_started()
                with pytest.raises(MessageResultUnknown):
                    await delivery.execute("mail", log.id, send=send, result_values=result_values)
                return "local-result"

            await delivery.execute("mail", log.id, send=send, result_values=result_values)
            await delivery.execute("mail", log.id, send=send, result_values=result_values)
            assert calls == [log.id]


async def test_registration_and_logout_revoke_cookie_and_session(system_app):
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        configuration = (await client.get("/admin-api/system/auth/registration-enabled")).json()
        assert configuration["code"] == 0 and configuration["data"] is True
        payload = {
            "username": "r" + uuid4().hex[:10],
            "nickname": "Registered",
            "password": "FlowPass123!",
        }
        response = (await client.post("/admin-api/system/auth/register", json=payload)).json()
        assert response["code"] == 0, response
        assert "refreshToken" not in response["data"]
        client.headers["Authorization"] = "Bearer " + response["data"]["accessToken"]
        assert (await client.get("/admin-api/system/auth/codes")).json()["code"] == 0
        permissions = (await client.get("/admin-api/system/auth/get-permission-info")).json()
        assert permissions["code"] == 0 and permissions["data"]["roles"] == []
        result = (
            await client.post(
                "/admin-api/system/auth/logout", headers={"Origin": "http://testserver"}
            )
        ).json()
        assert result["code"] == 0, result
        assert client.cookies.get("system_refresh") is None
        assert (await client.get("/admin-api/system/auth/codes")).json()[
            "code"
        ] == SecurityErrorCodes.REVOKED.code
        assert (await client.post("/admin-api/system/auth/register", json=payload)).json()[
            "code"
        ] != 0


async def test_login_and_current_user(system_app):
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/admin-api/system/auth/login",
            json={
                "username": "admin",
                "password": system_app.state.test_credentials["admin_password"],
            },
        )
        body = response.json()
        assert body["code"] == 0, body
        assert "refreshToken" not in body["data"]
        assert client.cookies.get("system_refresh")
        client.headers["Authorization"] = "Bearer " + body["data"]["accessToken"]
        application = system_app.state.application_context
        with application.execution(), system_app.state.database.scope():
            async with application.container.get(SecurityService).authorized(
                body["data"]["accessToken"],
                RoutePolicy(realm=SecurityRealm.ACCOUNT),
            ):
                assert application.container.get(SecurityService).context.require().account_id
        response = await client.get("/admin-api/system/auth/get-permission-info")
        assert response.json()["code"] == 0, response.json()
        assert response.json()["data"]["user"]["username"] == "admin"


async def test_batch_announcement_delete_uses_repeated_ids(admin_client, system_database):
    ids = []
    for _ in range(3):
        created = (
            await admin_client.post(
                "/admin-api/system/announcement/create",
                json={
                    "title": "Batch" + uuid4().hex,
                    "content": "Test",
                    "publisher": "test",
                    "status": 0,
                    "category": 1,
                },
            )
        ).json()
        assert created["code"] == 0, created
        ids.append(created["data"])
    for params in ({}, {"ids": ""}, {"ids": ",".join(ids)}, [("ids", ids[0]), ("ids", "invalid")]):
        rejected = (
            await admin_client.delete("/admin-api/system/announcement/delete-list", params=params)
        ).json()
        assert rejected["code"] == 422, rejected
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT id FROM system_announcement WHERE id IN (%s,%s,%s) AND deleted=0", ids
        )
        assert {str(row[0]) for row in cursor.fetchall()} == set(ids)
    deleted = (
        await admin_client.delete(
            "/admin-api/system/announcement/delete-list",
            params=[("ids", value) for value in ids[:2]],
        )
    ).json()
    assert deleted["code"] == 0 and deleted["data"] == 2, deleted
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT id FROM system_announcement WHERE id IN (%s,%s,%s) AND deleted=0", ids
        )
        assert [str(row[0]) for row in cursor.fetchall()] == ids[2:]
    single = (
        await admin_client.delete(
            "/admin-api/system/announcement/delete-list", params={"ids": ids[2]}
        )
    ).json()
    assert single["code"] == 0 and single["data"] == 1, single


async def test_notice_read_requires_json_string_array(admin_client):
    path = "/admin-api/system/notification/message/update-read"
    for ids in ([], "1,2", [1], ["1,2"]):
        rejected = (await admin_client.put(path, json={"ids": ids})).json()
        assert rejected["code"] == 422, rejected
    accepted = (await admin_client.put(path, json={"ids": [str((1 << 63) - 1)]})).json()
    assert accepted["code"] == 0 and accepted["data"] is True, accepted


async def test_announcement_publisher_contract_rejects_before_database_write(
    admin_client, system_database
):
    payload = {"title": "Publisher" + uuid4().hex, "content": "Test", "status": 0, "category": 1}
    for fields in ({}, {"publisher": None}, {"publisher": ""}, {"publisher": "x" * 65}):
        response = (
            await admin_client.post(
                "/admin-api/system/announcement/create", json={**payload, **fields}
            )
        ).json()
        assert response["code"] == 422, response
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM system_announcement WHERE title=%s", (payload["title"],)
        )
        assert cursor.fetchone()[0] == 0
    created = (
        await admin_client.post(
            "/admin-api/system/announcement/create", json={**payload, "publisher": "Editor"}
        )
    ).json()
    assert created["code"] == 0, created
    changed = (
        await admin_client.put(
            "/admin-api/system/announcement/update",
            json={**payload, "id": created["data"], "publisher": "Updated"},
        )
    ).json()
    assert changed["code"] == 0, changed
    rejected = (
        await admin_client.put(
            "/admin-api/system/announcement/update",
            json={**payload, "id": created["data"], "publisher": None},
        )
    ).json()
    assert rejected["code"] == 422, rejected
    found = (
        await admin_client.get("/admin-api/system/announcement/get", params={"id": created["data"]})
    ).json()
    assert found["code"] == 0 and found["data"]["publisher"] == "Updated", found


async def test_sms_channel_cannot_change_provider_but_can_rotate_key(admin_client):
    from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

    payload = {
        "signature": "Provider",
        "code": "ALIYUN",
        "status": 0,
        "apiKey": "test-key",
        "apiSecret": "first",
    }
    invalid = (
        await admin_client.post(
            "/admin-api/system/sms/channel/create", json={**payload, "signature": "x" * 13}
        )
    ).json()
    assert invalid["code"] == 422, invalid
    created = (await admin_client.post("/admin-api/system/sms/channel/create", json=payload)).json()
    assert created["code"] == 0, created
    rejected = (
        await admin_client.put(
            "/admin-api/system/sms/channel/update",
            json={**payload, "id": created["data"], "code": "TENCENT", "apiKey": "key sdk-app"},
        )
    ).json()
    assert rejected["code"] == ErrorCodeConstants.SMS_CHANNEL_CODE_IMMUTABLE.code, rejected
    updated = (
        await admin_client.put(
            "/admin-api/system/sms/channel/update",
            json={**payload, "id": created["data"], "apiSecret": "rotated"},
        )
    ).json()
    assert updated["code"] == 0, updated
    found = (
        await admin_client.get("/admin-api/system/sms/channel/get", params={"id": created["data"]})
    ).json()
    assert found["code"] == 0 and found["data"]["code"] == "ALIYUN", found


async def test_mail_controller_camel_input_reaches_structured_log_command(
    admin_client, system_database
):
    from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

    suffix = uuid4().hex[:10]
    account = (
        await admin_client.post(
            "/admin-api/system/mail/account/create",
            json={
                "mail": "sender@example.com",
                "username": "sender",
                "password": "test-only",
                "host": "smtp.example.com",
                "port": 465,
                "sslEnable": True,
                "starttlsEnable": False,
            },
        )
    ).json()
    assert account["code"] == 0, account
    template = (
        await admin_client.post(
            "/admin-api/system/mail/template/create",
            json={
                "name": "Contract",
                "code": "contract_" + suffix,
                "accountId": account["data"],
                "nickname": "Contract",
                "title": "Hello",
                "content": "Hello {name}",
                "status": 0,
            },
        )
    ).json()
    assert template["code"] == 0, template

    sent = (
        await admin_client.post(
            "/admin-api/system/mail/template/send-mail",
            json={
                "toMails": ["recipient@example.com"],
                "ccMails": ["cc@example.com"],
                "bccMails": ["bcc@example.com"],
                "templateCode": "contract_" + suffix,
                "templateParams": {"name": "Contract"},
            },
        )
    ).json()
    assert sent["code"] == ErrorCodeConstants.MAIL_TEMPLATE_DISABLED.code, sent
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM system_mail_log WHERE template_code=%s",
            ("contract_" + suffix,),
        )
        assert cursor.fetchone()[0] == 0


async def test_export_query_keeps_selected_fields_with_filters(admin_client):
    from io import BytesIO

    from openpyxl import load_workbook

    exported = await admin_client.get(
        "/admin-api/system/mail/template/export-excel",
        params={"fields": "name", "pageSize": 5, "status": 0},
    )
    assert exported.content.startswith(b"PK"), exported.text[:200]
    workbook = load_workbook(BytesIO(exported.content), read_only=True)
    try:
        assert len(next(workbook.active.iter_rows(values_only=True))) == 1
    finally:
        workbook.close()


async def test_social_binding_uses_server_identity(admin_client, monkeypatch):
    from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
    from module_system.service.social.social_user_service_impl import SocialUserServiceImpl

    captured = []

    async def bind(self, req):
        captured.append(req)
        return "contract-openid"

    monkeypatch.setattr(SocialUserServiceImpl, "bind_social_user", bind)
    payload = {"type": next(iter(SocialTypeEnum)).code, "code": "test-code", "state": "state"}
    result = (await admin_client.post("/admin-api/system/social/user/bind", json=payload)).json()
    assert result["code"] == 0, result
    assert captured[0].user_id > 0 and captured[0].user_type == 2
    invalid = (
        await admin_client.post(
            "/admin-api/system/social/user/bind", json={**payload, "userId": "999"}
        )
    ).json()
    assert invalid["code"] == 422, invalid
    assert len(captured) == 1


async def test_user_import_form_vo_preserves_camel_case_flag(admin_client, monkeypatch):
    from io import BytesIO

    from openpyxl import Workbook

    from module_system.controller.admin.user.vo.user.user_import_resp_vo import UserImportRespVO
    from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl

    captured = []

    async def receive_import(self, rows, is_update_support):
        captured.append((rows, is_update_support))
        return UserImportRespVO(create_usernames=[], update_usernames=[], failure_usernames={})

    monkeypatch.setattr(AdminUserServiceImpl, "import_user_list", receive_import)
    workbook = Workbook()
    workbook.active.append(["用户账号", "用户昵称"])
    workbook.active.append(["contract-user", "Contract User"])
    content = BytesIO()
    workbook.save(content)
    workbook.close()
    result = (
        await admin_client.post(
            "/admin-api/system/user/import",
            data={"updateSupport": "true"},
            files={
                "file": (
                    "users.xlsx",
                    content.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    ).json()
    assert result["code"] == 0, result
    assert captured[0][1] is True
    assert captured[0][0][0].username == "contract-user"


async def test_online_device_path_vo_and_verified_session(admin_client):
    from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

    result = (await admin_client.get("/admin-api/system/user/profile/online-devices")).json()
    assert result["code"] == 0, result
    assert any(device["isCurrent"] for device in result["data"])
    denied = (await admin_client.delete("/admin-api/system/user/profile/online-devices/1")).json()
    assert denied["code"] == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code, denied


async def test_online_devices_show_latest_token_per_family_after_rotation():
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from framework.common.enums import UserTypeEnum
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
    from module_system.service.user.user_profile_service_impl import UserProfileServiceImpl

    laptop_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    phone_ua = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
    )

    def token(token_id, family_id, created_at, *, revoked, user_agent):
        return OAuth2AccessTokenDO(
            id=token_id,
            family_id=family_id,
            token_digest=f"digest-{token_id}",
            create_time=created_at,
            expires_time=datetime.max,
            revoked=revoked,
            user_info={"user_agent": user_agent},
        )

    old = token(101, "laptop", datetime(2026, 1, 1), revoked=False, user_agent=laptop_ua)
    other = token(201, "phone", datetime(2026, 1, 2), revoked=False, user_agent=phone_ua)
    current = token(102, old.family_id, datetime(2026, 1, 3), revoked=False, user_agent=laptop_ua)
    service = UserProfileServiceImpl()
    service.oauth2_token_service = SimpleNamespace(
        get_active_access_tokens_by_user_id=AsyncMock(return_value=[old, other, current])
    )
    session = SimpleNamespace(account_id="1", token_digest=current.token_digest)

    devices = await service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert len(devices) == 2
    assert [(d.token_id, d.is_current, d.online) for d in devices] == [
        (str(current.id), True, True),
        (str(other.id), False, True),
    ]


async def test_sms_controller_structured_command_persists_disabled_template_log(
    admin_client, system_app, system_database
):
    from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
    from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
    from module_system.dal.mapper.sms.sms_channel_mapper import SmsChannelMapper
    from module_system.dal.mapper.sms.sms_template_mapper import SmsTemplateMapper
    from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

    code = "contract_" + uuid4().hex[:10]
    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        security = application.container.get(SecurityService)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            channel = await application.container.get(SmsChannelMapper).insert(
                SmsChannelDO(
                    signature="Contract",
                    code="ALIYUN",
                    status=0,
                    api_key="test-only",
                    api_secret="test-only",
                )
            )
            await application.container.get(SmsTemplateMapper).insert(
                SmsTemplateDO(
                    type=1,
                    status=0,
                    code=code,
                    name="Contract",
                    content="Code {code}",
                    params=["code"],
                    api_template_id="test",
                    channel_id=channel.id,
                    channel_code="ALIYUN",
                )
            )
    result = (
        await admin_client.post(
            "/admin-api/system/sms/template/send-sms",
            json={
                "mobile": "13800138000",
                "templateCode": code,
                "templateParams": {"code": "1234"},
            },
        )
    ).json()
    assert result["code"] == ErrorCodeConstants.SMS_CHANNEL_DISABLE.code, result
    with system_database[2].cursor() as cursor:
        cursor.execute("UPDATE system_sms_channel SET status=1 WHERE id=%s", (channel.id,))
    system_database[2].commit()
    template_disabled = (
        await admin_client.post(
            "/admin-api/system/sms/template/send-sms",
            json={
                "mobile": "13800138000",
                "templateCode": code,
                "templateParams": {"code": "1234"},
            },
        )
    ).json()
    assert template_disabled["code"] == ErrorCodeConstants.SMS_TEMPLATE_DISABLED.code, (
        template_disabled
    )
    with system_database[2].cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM system_sms_log WHERE template_code=%s", (code,))
        assert cursor.fetchone()[0] == 0


async def test_permission_cache_invalidation_obeys_transaction_commit(admin_client, system_app):
    from framework.starter_cache.core.cache_handler import CacheHandler
    from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
    from module_system.service.permission.permission_cache_service import PermissionCacheService

    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        security = application.container.get(SecurityService)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            cache = application.container.get(CacheHandler)
            service = application.container.get(PermissionCacheService)
            key = "contract-" + uuid4().hex
            await cache.set(SystemCacheKeyConstants.ROLE, key, None)
            cached = await cache.get(SystemCacheKeyConstants.ROLE, key)
            assert cached.hit and cached.value is None
            redis = cache.get_client(SystemCacheKeyConstants.ROLE)
            ttl = await redis.ttl(cache.build_full_key(SystemCacheKeyConstants.ROLE, key))
            assert 0 < ttl <= 3600
            with pytest.raises(RuntimeError, match="rollback"):
                async with system_app.state.database.transaction():
                    await service.invalidate_role_caches()
                    assert (await cache.get(SystemCacheKeyConstants.ROLE, key)).hit
                    raise RuntimeError("rollback")
            assert (await cache.get(SystemCacheKeyConstants.ROLE, key)).hit
            async with system_app.state.database.transaction():
                await service.invalidate_role_caches()
            assert not (await cache.get(SystemCacheKeyConstants.ROLE, key)).hit


async def test_manual_announcement_publish_is_atomic_and_does_not_mutate_template(
    admin_client, system_app, monkeypatch
):
    from framework.common.exception.exceptions.service_exception import ServiceException
    from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
    from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
    from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
    from module_system.dal.mapper.announcement.announcement_mapper import AnnouncementMapper
    from module_system.dal.mapper.notification.notice_log_mapper import NoticeLogMapper
    from module_system.dal.mapper.notification.notice_mapper import NoticeMapper
    from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
    from module_system.framework.notification.model.notification_dispatch_result import (
        NotificationDispatchResult,
    )
    from module_system.service.announcement.announcement_service import AnnouncementService

    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        security = application.container.get(SecurityService)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            mapper = application.container.get(AnnouncementMapper)
            service = application.container.get(AnnouncementService)
            notices = application.container.get(NoticeMapper)
            messages = application.container.get(NoticeMessageMapper)
            logs = application.container.get(NoticeLogMapper)
            template = await notices.select_by_code("system_announcement_publish")
            original_template = (template.title, template.content, list(template.channels))
            title = uuid4().hex + "公告" * 34
            announcement = await mapper.insert(
                AnnouncementDO(
                    title=title, content="Manual", status=0, category=1, publisher="test"
                )
            )
            assert await service.publish_announcement(announcement.id)
            count = await messages.count(NoticeMessageDO.notice_title == title)
            assert count > 0
            assert await logs.count(NoticeLogDO.notice_title == title) == 1
            assert not await service.publish_announcement(announcement.id)
            assert await messages.count(NoticeMessageDO.notice_title == title) == count
            template = await notices.select_by_code("system_announcement_publish")
            assert (template.title, template.content, template.channels) == original_template

            failed_title = "Rollback" + uuid4().hex
            failed = await mapper.insert(
                AnnouncementDO(
                    title=failed_title, content="Fail", status=0, category=1, publisher="test"
                )
            )
            original_send = service.notice_service.send_notice_direct

            async def fail_after_persistence(req):
                await original_send(req)
                raise RuntimeError("notification failure")

            monkeypatch.setattr(
                service.notice_service, "send_notice_direct", fail_after_persistence
            )
            with pytest.raises(RuntimeError, match="notification failure"):
                await service.publish_announcement(failed.id)
            assert (await mapper.select_by_id(failed.id)).status == 0
            assert await messages.count(NoticeMessageDO.notice_title == failed_title) == 0
            assert await logs.count(NoticeLogDO.notice_title == failed_title) == 0

            async def reject_dispatch(_notice, users, _context=None):
                failed_ids = {user.id for user in users}
                return NotificationDispatchResult(
                    total_count=len(failed_ids),
                    delivered_user_ids=set(),
                    success_user_ids=set(),
                    skipped_user_ids=set(),
                    failed_user_ids=failed_ids,
                    failure_reasons=["渠道处理器执行异常"],
                )

            monkeypatch.setattr(service.notice_service, "send_notice_direct", original_send)
            monkeypatch.setattr(
                service.notice_service.notification_dispatcher, "send_notification", reject_dispatch
            )
            with pytest.raises(ServiceException):
                await service.publish_announcement(failed.id)
            assert (await mapper.select_by_id(failed.id)).status == 0
            assert await logs.count(NoticeLogDO.notice_title == failed_title) == 0


async def test_notice_message_api_marks_only_the_requested_user_messages(admin_client, system_app):
    from module_system.api.notification.dto.notice_message_mark_read_req_dto import (
        NoticeMessageMarkReadReqDTO,
    )
    from module_system.api.notification.notice_message_api import NoticeMessageApi
    from module_system.dal.mapper.notification.notice_mapper import NoticeMapper
    from module_system.service.notification.notice_message_service import NoticeMessageService

    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        security = application.container.get(SecurityService)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ) as identity:
            user_id = int(identity.account_id)
            notice = await application.container.get(NoticeMapper).select_by_code(
                "system_announcement_publish"
            )
            message_id = await application.container.get(
                NoticeMessageService
            ).create_notice_message(
                NoticeMessageCreateBO(
                    user_id=user_id,
                    user_type=2,
                    notice=notice,
                    sent_channels=["INTERNAL"],
                    publisher_info=None,
                )
            )
            api = application.container.get(NoticeMessageApi)
            assert (
                await api.mark_read(
                    NoticeMessageMarkReadReqDTO(
                        user_id=user_id + 1, user_type=2, notice_message_id=message_id
                    )
                )
                == 0
            )
            request = NoticeMessageMarkReadReqDTO(
                user_id=user_id, user_type=2, notice_message_id=message_id
            )
            assert await api.mark_read(request) == 1
            assert await api.mark_read(request) == 0


@pytest.mark.parametrize(
    "path",
    [
        "user/page",
        "user/profile/get",
        "dept/list",
        "dept/post/page",
        "permission/role/page",
        "permission/menu/list",
        "dict/type/page",
        "dict/data/page",
        "logger/login-log/page",
        "logger/operate-log/page",
        "mail/account/page",
        "mail/template/page",
        "mail/log/page",
        "sms/channel/page",
        "sms/template/page",
        "sms/log/page",
        "social/client/page",
        "social/user/page",
        "oauth2/client/page",
        "oauth2/token/page",
        "notification/page",
        "announcement/page",
    ],
)
async def test_read_endpoints(admin_client, path):
    response = await admin_client.get("/admin-api/system/" + path)
    assert response.status_code == 200, response.text
    assert response.json()["code"] == 0, response.json()


async def test_department_and_user_crud(admin_client):
    suffix = uuid4().hex[:10]
    department = {"name": "Test" + suffix, "parentId": "0", "sort": 1, "status": 1}
    result = (await admin_client.post("/admin-api/system/dept/create", json=department)).json()
    assert result["code"] == 0, result
    identifier = result["data"]
    assert isinstance(identifier, str)
    user = {
        "username": "u" + suffix,
        "nickname": "Tester",
        "password": "FlowPass123!",
        "deptId": identifier,
        "postIds": [],
    }
    result = (await admin_client.post("/admin-api/system/user/create", json=user)).json()
    assert result["code"] == 0, result
    user_id = result["data"]
    assert isinstance(user_id, str)
    found = (await admin_client.get("/admin-api/system/user/get", params={"id": user_id})).json()
    assert found["code"] == 0, found
    assert found["data"]["deptId"] == identifier
    result = (
        await admin_client.delete("/admin-api/system/user/delete", params={"id": user_id})
    ).json()
    assert result["code"] == 0, result
    result = (
        await admin_client.delete("/admin-api/system/dept/delete", params={"id": identifier})
    ).json()
    assert result["code"] == 0, result


async def test_rotation_replay_and_logout(system_app):
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        login = (
            await client.post(
                "/admin-api/system/auth/login",
                json={
                    "username": "admin",
                    "password": system_app.state.test_credentials["admin_password"],
                },
            )
        ).json()
        assert login["code"] == 0, login
        old_access = login["data"]["accessToken"]
        old_refresh = client.cookies.get("system_refresh")
        response = await client.post(
            "/admin-api/system/auth/refresh-token",
            headers={"Origin": "http://testserver", "Authorization": "Bearer " + old_access},
        )
        refreshed = response.json()
        assert refreshed["code"] == 0, refreshed
        assert client.cookies.get("system_refresh") != old_refresh
        old_result = (
            await client.get(
                "/admin-api/system/auth/codes", headers={"Authorization": "Bearer " + old_access}
            )
        ).json()
        assert old_result["code"] == SecurityErrorCodes.REVOKED.code
        new_access = refreshed["data"]["accessToken"]
        replay = (
            await client.post(
                "/admin-api/system/auth/refresh-token",
                headers={
                    "Origin": "http://testserver",
                    "Authorization": "Bearer " + old_access,
                    "Cookie": "system_refresh=" + old_refresh,
                },
            )
        ).json()
        assert replay["code"] == SecurityErrorCodes.REVOKED.code, replay
        result = (
            await client.get(
                "/admin-api/system/auth/codes", headers={"Authorization": "Bearer " + new_access}
            )
        ).json()
        assert result["code"] == SecurityErrorCodes.REVOKED.code, result


async def test_openapi_and_public_boundaries(system_app):
    document = system_app.openapi()
    assert "/admin-api/system/auth/login" in document["paths"]
    callback = document["paths"]["/admin-api/system/sms/callback"]["post"]
    (parameter,) = callback["parameters"]
    assert parameter["name"] == "token" and parameter["in"] == "query"
    assert parameter["required"] is True
    assert parameter["schema"]["type"] == "string"
    assert parameter["schema"]["maxLength"] == 91
    assert not any(path.startswith("/weapp-api/system/") for path in document["paths"])
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        response = await client.get("/admin-api/system/user/page")
        assert response.json()["code"] == SecurityErrorCodes.MISSING.code
        response = await client.post("/admin-api/system/auth/refresh-token")
        assert response.json()["code"] == SecurityErrorCodes.ORIGIN.code


async def test_role_assignment_and_permission_revocation(admin_client, system_app):
    suffix = uuid4().hex[:8]
    result = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": "p" + suffix,
                "nickname": "Permission",
                "password": "FlowPass123!",
                "postIds": [],
            },
        )
    ).json()
    assert result["code"] == 0, result
    user_id = result["data"]
    result = (
        await admin_client.post(
            "/admin-api/system/permission/role/create",
            json={"name": "Role" + suffix, "code": "test" + suffix, "sort": 1},
        )
    ).json()
    assert result["code"] == 0, result
    role_id = result["data"]
    initial_roles = (
        await admin_client.get(
            "/admin-api/system/permission/list-user-roles", params={"userId": user_id}
        )
    ).json()
    assert initial_roles["code"] == 0, initial_roles
    result = (
        await admin_client.post(
            "/admin-api/system/permission/assign-user-role",
            json={
                "userId": user_id,
                "roleIds": [role_id],
                "authorizationRevision": initial_roles["data"]["authorizationRevision"],
            },
        )
    ).json()
    assert result["code"] == 0, result
    async with AsyncClient(
        transport=ASGITransport(app=system_app, client=("127.0.0.2", 10000)),
        base_url="http://testserver",
    ) as user:
        result = (
            await user.post(
                "/admin-api/system/auth/login",
                json={"username": "p" + suffix, "password": "FlowPass123!"},
            )
        ).json()
        assert result["code"] == 0, result
        user.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
        before = (await user.get("/admin-api/system/auth/get-permission-info")).json()
        assert before["code"] == 0, before
        assert "test" + suffix in before["data"]["roles"]
        assert (await user.get("/admin-api/system/user/page")).json()[
            "code"
        ] == SecurityErrorCodes.DENIED.code
        menus = (await admin_client.get("/admin-api/system/permission/menu/list")).json()
        assert menus["code"] == 0, menus
        query_menu = next(
            row["id"] for row in menus["data"] if row["permission"] == "system:user:query"
        )
        dept_menu = next(
            row["id"] for row in menus["data"] if row["permission"] == "system:dept:query"
        )
        initial_menus = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()
        assert initial_menus["code"] == 0, initial_menus
        revision = initial_menus["data"]["authorizationRevision"]
        for menu_ids in [
            [query_menu, dept_menu],
            [query_menu, dept_menu],
            [dept_menu],
            [query_menu, dept_menu],
            [],
        ]:
            assigned = (
                await admin_client.post(
                    "/admin-api/system/permission/assign-role-menu",
                    json={
                        "roleId": role_id,
                        "menuIds": menu_ids,
                        "authorizationRevision": revision,
                    },
                )
            ).json()
            assert assigned["code"] == 0 and assigned["data"] is True, assigned
            selected = (
                await admin_client.get(
                    "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
                )
            ).json()
            assert selected["code"] == 0, selected
            assert set(selected["data"]["menuIds"]) == set(menu_ids)
            revision = selected["data"]["authorizationRevision"]
            assert (await user.get("/admin-api/system/user/page")).json()["code"] == (
                0 if query_menu in menu_ids else SecurityErrorCodes.DENIED.code
            )
        current_roles = (
            await admin_client.get(
                "/admin-api/system/permission/list-user-roles", params={"userId": user_id}
            )
        ).json()
        assert current_roles["code"] == 0, current_roles
        result = (
            await admin_client.post(
                "/admin-api/system/permission/assign-user-role",
                json={
                    "userId": user_id,
                    "roleIds": [],
                    "authorizationRevision": current_roles["data"]["authorizationRevision"],
                },
            )
        ).json()
        assert result["code"] == 0, result
        after = (await user.get("/admin-api/system/auth/get-permission-info")).json()
        assert after["code"] == 0, after
        assert after["data"]["roles"] == []
        result = (
            await admin_client.put(
                "/admin-api/system/user/update-password",
                json={"id": user_id, "password": "NewPassword123"},
            )
        ).json()
        assert result["code"] == 0, result
        assert (await user.get("/admin-api/system/auth/codes")).json()[
            "code"
        ] == SecurityErrorCodes.CREDENTIALS.code


async def test_database_rollback_and_authentication_read_boundary(system_app, admin_client):
    from sqlalchemy import select, text

    from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
        DataPermissionErrorCodes,
    )
    from framework.starter_data_permission.exception.data_permission_exception import (
        DataPermissionException,
    )
    from framework.starter_database.query.authentication_reader import AuthenticationReader
    from module_system.dal.dataobject.dept.dept_do import DeptDO
    from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
    from module_system.dal.mapper.dept.dept_mapper import DeptMapper

    application = system_app.state.application_context
    database = system_app.state.database
    with application.execution(), database.scope():
        security = application.container.get(SecurityService)
        async with security.authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            mapper = application.container.get(DeptMapper)
            name = "rollback" + uuid4().hex[:8]
            with pytest.raises(RuntimeError, match="rollback-marker"):
                async with database.transaction():
                    entry = await mapper.insert(DeptDO(name=name, parent_id=0, sort=0, status=1))
                    assert entry.id
                    assert entry.creator == security.context.require().account_id
                    raise RuntimeError("rollback-marker")
            assert await mapper.select_list(DeptDO.name == name) == []
        reader = AuthenticationReader(database, (AdminUserDO,))
        with pytest.raises(ValueError):
            await reader.read(select(DeptDO.__table__))
        with pytest.raises(ValueError):
            await reader.read(text("SELECT * FROM system_users"))
        with pytest.raises(DataPermissionException) as missing_scope:
            async with database.read_session() as session:
                await session.execute(select(AdminUserDO))
        assert missing_scope.value.error_code is DataPermissionErrorCodes.MISSING


async def test_excel_export_and_snowflake_input(admin_client):
    response = await admin_client.get("/admin-api/system/user/export-excel")
    assert response.status_code == 200
    assert "spreadsheetml" in response.headers["content-type"], response.text
    assert response.content.startswith(b"PK")
    response = await admin_client.put(
        "/admin-api/system/dept/update-status", json={"id": 10100000020001, "status": 1}
    )
    assert response.json()["code"] == 422


async def test_audit_records_are_persistent_and_hide_passwords(system_database):
    _, _, connection = system_database
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT result, action, extra FROM system_operate_log WHERE result = 'success'"
        )
        rows = cursor.fetchall()
    assert rows
    assert all(
        "FlowPass123!" not in action + extra and "$2b$" not in action + extra
        for _, action, extra in rows
    )


@pytest.mark.unit
async def test_token_lookup_rejects_duplicate_locator(sqlite_auth_app, monkeypatch):
    from unittest.mock import AsyncMock

    from framework.starter_database.query.authentication_reader import AuthenticationReader
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO

    read = AsyncMock(return_value=[{"id": 1}, {"id": 2}])
    monkeypatch.setattr(AuthenticationReader, "_read_primary", read)
    with pytest.raises(ValueError, match="令牌定位键不唯一"):
        await AuthenticationReader.token_exists(
            sqlite_auth_app.session_provider,
            OAuth2AccessTokenDO,
            token_digest="a" * 64,
            application_id="admin",
            domain="admin",
        )
    read.assert_awaited_once()


@pytest.mark.unit
async def test_oauth2_open_routes_use_authentication_context():
    from inspect import signature

    from module_system.controller.admin.oauth2.oauth2_open_controller import Oauth2OpenController
    from module_system.definitions.constants.public_context_constants import PublicContextConstants

    for endpoint in (
        Oauth2OpenController.post_access_token,
        Oauth2OpenController.revoke_token,
        Oauth2OpenController.check_token,
    ):
        policy = vars(endpoint)[RoutePolicy.ATTRIBUTE]
        assert policy.requires_identity is False
        assert policy.public_context == PublicContextConstants.AUTHENTICATION
        assert "workloads" not in signature(endpoint).parameters


@pytest.mark.unit
async def test_oauth2_client_and_authorization_code_lifecycle(sqlite_auth_app):
    from datetime import UTC, datetime

    from sqlalchemy import insert

    from framework.common.enums import StatusEnum, UserTypeEnum
    from framework.starter_security.public import OpaqueToken
    from module_system.dal.dataobject.dept.dept_do import DeptDO
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.dataobject.oauth2.oauth2_code_do import OAuth2CodeDO
    from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
    from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
    from module_system.service.oauth2.oauth2_grant_service import OAuth2GrantService
    from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    database = sqlite_auth_app.session_provider
    application = sqlite_auth_app.application
    client = sqlite_auth_app.client
    redirect = "http://localhost/callback"
    now = datetime.now(UTC).replace(tzinfo=None)
    models = (
        DeptDO,
        AdminUserDO,
        OAuth2ClientDO,
        OAuth2CodeDO,
        OAuth2AccessTokenDO,
        OAuth2RefreshTokenDO,
        AuthorizationRevisionDO,
    )
    entry = database._transactions.registry.acquire(readonly=False)
    try:
        async with entry.engine.begin() as conn:
            await conn.run_sync(
                AdminUserDO.metadata.create_all, tables=[m.__table__ for m in models]
            )
            await conn.execute(
                insert(AuthorizationRevisionDO).values(
                    id=1, revision=1, create_time=now, update_time=now
                )
            )
            await conn.execute(
                insert(AdminUserDO).values(
                    id=1001, username="admin_a", nickname="管理员", create_time=now, update_time=now
                )
            )
            for key, name, kind, grants in (
                (101, "default", UserTypeEnum.ADMIN, ["authorization_code", "refresh_token"]),
                (102, "other", UserTypeEnum.ADMIN, ["authorization_code", "refresh_token"]),
                (103, "machine", UserTypeEnum.CLIENT, ["client_credentials"]),
            ):
                await conn.execute(
                    insert(OAuth2ClientDO).values(
                        id=key,
                        client_id=name,
                        secret=f"test-{name}-secret",
                        name=name,
                        logo="",
                        status=StatusEnum.ENABLE.code,
                        user_type=kind.code,
                        access_token_validity_seconds=1800,
                        refresh_token_validity_seconds=86400,
                        redirect_uris=[redirect],
                        authorized_grant_types=grants,
                        scopes=["user.read"],
                        create_time=now,
                        update_time=now,
                    )
                )
    finally:
        entry.release()

    token_url = "/admin-api/system/oauth2/open/token"
    check_url = "/admin-api/system/oauth2/open/check-token"
    machine = ("machine", "test-machine-secret")
    primary = ("default", "test-default-secret")
    other = ("other", "test-other-secret")
    issued = (
        await client.post(token_url, data={"grant_type": "client_credentials"}, auth=machine)
    ).json()
    assert issued["code"] == 0, issued
    machine_token = issued["data"]["accessToken"]
    checked = (await client.post(check_url, params={"token": machine_token}, auth=machine)).json()
    assert checked["code"] == 0, checked
    assert checked["data"]["clientId"] == "machine"
    assert checked["data"]["userType"] == UserTypeEnum.CLIENT.code
    with application.execution(), database.scope():
        container = application.container
        service = container.get(OAuth2TokenService)
        session = await service.resolve_session(
            OpaqueToken.digest(machine_token),
            application_id=container.get(SecurityService).settings.application_id,
            domain="admin",
        )
        assert session.realm is SecurityRealm.CLIENT
        assert session.account_id == "client:103"
        assert await service.token_exists(machine_token, refresh=False, domain="admin")
        assert not await service.token_exists(machine_token, refresh=False, domain="member")
        async with container.get(SystemWorkloadService).scope("system.auth"):
            code = await container.get(OAuth2GrantService).grant_authorization_code_for_code(
                1001, UserTypeEnum.ADMIN.code, "default", ["user.read"], redirect, "state-1"
            )

    exchange = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect,
        "state": "state-1",
    }
    refused = await client.post(
        token_url, data=exchange, auth=primary, headers={"Origin": "https://evil.example"}
    )
    assert refused.json()["code"] == SecurityErrorCodes.ORIGIN.code
    wrong = await client.post(token_url, data=exchange, auth=other)
    assert wrong.json()["code"] == ErrorCodeConstants.OAUTH2_GRANT_CLIENT_ID_MISMATCH.code
    issued = (
        await client.post(
            token_url, data=exchange, auth=primary, headers={"Origin": "http://testserver"}
        )
    ).json()
    assert issued["code"] == 0, issued
    replay = await client.post(token_url, data=exchange, auth=primary)
    assert replay.json()["code"] == ErrorCodeConstants.OAUTH2_CODE_NOT_EXISTS.code
    access = {"token": issued["data"]["accessToken"]}
    assert (await client.post(check_url, params=access, auth=other)).json()[
        "code"
    ] == SecurityErrorCodes.DENIED.code
    checked = (await client.post(check_url, params=access, auth=primary)).json()
    assert checked["code"] == 0, checked
    assert checked["data"]["userId"] == "1001"
    assert checked["data"]["clientId"] == "default"
    assert checked["data"]["scopes"] == ["user.read"]

    refresh = {"grant_type": "refresh_token", "refresh_token": issued["data"]["refreshToken"]}
    assert (await client.post(token_url, data=refresh, auth=other)).json()[
        "code"
    ] == SecurityErrorCodes.INVALID.code
    refreshed = (await client.post(token_url, data=refresh, auth=primary)).json()
    assert refreshed["code"] == 0, refreshed
    rotated = {"token": refreshed["data"]["accessToken"]}
    assert rotated != access
    assert refreshed["data"]["refreshToken"] != refresh["refresh_token"]
    assert (await client.post(check_url, params=access, auth=primary)).json()[
        "code"
    ] == SecurityErrorCodes.REVOKED.code
    denied = (await client.delete(token_url, params=rotated, auth=other)).json()
    assert denied["code"] == 0 and denied["data"] is False
    assert (await client.post(check_url, params=rotated, auth=primary)).json()["code"] == 0
    revoked = (await client.delete(token_url, params=rotated, auth=primary)).json()
    assert revoked["code"] == 0 and revoked["data"] is True
    assert (await client.post(check_url, params=rotated, auth=primary)).json()[
        "code"
    ] == SecurityErrorCodes.REVOKED.code


async def test_oauth2_password_scope_and_code_consumption(admin_client, system_app):
    import base64
    from urllib.parse import parse_qs, urlsplit

    creds = system_app.state.test_credentials
    credential = base64.b64encode(
        f"{creds['default_client_id']}:{creds['default_client_secret']}".encode()
    ).decode()
    async with AsyncClient(
        transport=ASGITransport(app=system_app),
        base_url="http://testserver",
        headers={"Authorization": "Basic " + credential},
    ) as client:
        request = {
            "grant_type": "password",
            "username": creds["admin_username"],
            "password": creds["admin_password"],
            "scope": "user.read",
        }
        result = (await client.post("/admin-api/system/oauth2/open/token", data=request)).json()
        assert result["code"] == 0, result
        assert result["data"]["scope"] == "user.read"
        rejected = (
            await client.post(
                "/admin-api/system/oauth2/open/token", data={**request, "scope": "not.granted"}
            )
        ).json()
        assert rejected["code"] != 0
        authorization = (
            await admin_client.post(
                "/admin-api/system/oauth2/open/authorize",
                params={
                    "client_id": "default",
                    "redirect_uri": "http://localhost",
                    "auto_approve": "true",
                    "response_type": "code",
                    "scope": '{"user.read":true}',
                    "state": "test-state",
                },
            )
        ).json()
        assert authorization["code"] == 0, authorization
        code = parse_qs(urlsplit(authorization["data"]).query)["code"][0]
        exchange = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://localhost",
            "state": "test-state",
        }
        result = (await client.post("/admin-api/system/oauth2/open/token", data=exchange)).json()
        assert result["code"] == 0, result
        assert (await client.post("/admin-api/system/oauth2/open/token", data=exchange)).json()[
            "code"
        ] != 0


async def test_disabled_websocket_does_not_issue_tickets(admin_client):
    from framework.starter_websocket.public import WebSocketErrorCodes

    response = await admin_client.post(
        "/admin-api/system/auth/websocket-ticket", json={"audience": "system"}
    )
    assert response.json()["code"] == WebSocketErrorCodes.CLOSED.code
    assert response.json()["data"] is None


async def test_live_http_process(system_app):
    import asyncio
    import os
    import socket
    import subprocess
    import sys
    from pathlib import Path

    folder = Path(system_app.state.bootstrap.base_dir)
    temp = folder / "Temp/live-http"
    temp.mkdir(parents=True)
    import yaml

    values = yaml.safe_load((folder / "application.yaml").read_text(encoding="utf-8"))
    values["config"]["models"]["database"]["snowflake_machine_id"] = 914
    (temp / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment = dict(os.environ)
    environment.update(
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
        DUSHAN_CONFIG_DIR=str(temp),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=str(Path(__file__).resolve().parents[2] / "dushan-backend"),
    )
    with (temp / "server.log").open("wb") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "server.asgi:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "error",
            ],
            cwd=folder,
            env=environment,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            async with AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=5) as client:
                for _ in range(200):
                    assert process.poll() is None, (temp / "server.log").read_text(encoding="utf-8")
                    try:
                        response = await client.get("/health")
                        if response.status_code == 200:
                            break
                    except Exception as error:
                        from httpx import ConnectError

                        if not isinstance(error, ConnectError):
                            raise
                    await asyncio.sleep(0.1)
                else:
                    pytest.fail("live server did not become ready")
                response = await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "admin",
                        "password": system_app.state.test_credentials["admin_password"],
                    },
                )
                assert response.json()["code"] == 0, response.text
                response = await client.get(
                    "/admin-api/system/user/profile/get",
                    headers={"Authorization": "Bearer " + response.json()["data"]["accessToken"]},
                )
                assert response.json()["code"] == 0, response.text
        finally:
            process.terminate()
            process.wait(timeout=20)


async def test_message_proofs_bind_payload_audience_and_workload(admin_client, system_app):
    from framework.starter_security.core.opaque_token import OpaqueToken
    from framework.starter_security.exception.security_exception import SecurityException
    from framework.starter_security.spi.message_security_provider import MessageSecurityProvider
    from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        messages = application.container.get(MessageSecurityProvider)
        security = application.container.get(SecurityService)
        metadata = {"application_id": security.settings.application_id, "domain": "admin"}
        token = admin_client.headers["Authorization"].removeprefix("Bearer ")
        session = await application.container.get(OAuth2TokenService).resolve_session(
            OpaqueToken.digest(token), **metadata
        )
        proof = await messages.issue(session, b"mail-record-id", audience="system.mail.send")
        assert (
            await messages.verify(proof, b"mail-record-id", audience="system.mail.send", **metadata)
        ).family_id == session.family_id
        with pytest.raises(SecurityException):
            await messages.verify(proof, b"changed-record", audience="system.mail.send", **metadata)
        with pytest.raises(SecurityException):
            await messages.verify(proof, b"mail-record-id", audience="system.sms.send", **metadata)
        workload = await application.container.get(SystemWorkloadService).authenticate(
            "module_system", capability="system.mail.send", **metadata
        )
        proof = await messages.issue_workload(
            workload, b"mail-record-id", audience="system.mail.send", capability="system.mail.send"
        )
        received = await messages.verify_workload(
            proof, b"mail-record-id", audience="system.mail.send", **metadata
        )
        assert received.identity.capabilities == frozenset({"system.mail.send"})
        assert received.capability == "system.mail.send"
        with pytest.raises(SecurityException):
            await messages.issue_workload(
                workload,
                b"mail-record-id",
                audience="system.mail.send",
                capability="infra.arbitrary",
            )


async def test_system_module_requires_data_permission_at_startup(system_app, tmp_path):
    import yaml

    from server.bootstrap.bootstrap_error import BootstrapError
    from server.starter_server import StarterServer

    source = system_app.state.bootstrap.base_dir / "application.yaml"
    values = yaml.safe_load(source.read_text(encoding="utf-8"))
    values["config"]["models"]["data_permission"]["enabled"] = False
    values["config"]["models"]["database"]["snowflake_machine_id"] = 915
    values["banner"]["enabled"] = False
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=tmp_path, app_env="dev", environ={})
    with pytest.raises(BootstrapError) as caught:
        async with app.router.lifespan_context(app):
            pytest.fail("启用 system 但关闭数据权限的应用不能就绪")
    error = caught.value.__cause__
    assert isinstance(error, ValueError), repr(error)
    assert str(error) == "存在映射模型时必须启用数据权限并显式声明访问策略"


@pytest.mark.parametrize(
    ("language", "required", "length", "duplicate", "limit"),
    [
        (
            "en-US",
            "Enter a position name.",
            "The position code cannot exceed 64 characters.",
            "Notification channel INTERNAL is listed more than once.",
            "You can look up at most 100 user IDs at a time.",
        ),
        (
            "zh-CN",
            "岗位名称不能为空",
            "岗位编码长度不能超过64个字符",
            "通知渠道不能重复：INTERNAL",
            "单次最多查询 100 个用户编号",
        ),
    ],
)
async def test_system_errors_follow_request_language(
    admin_client, language, required, length, duplicate, limit
):
    """同一个客户端切换语言后，静态校验、动态校验和带参数的业务错误一起切换。"""
    headers = {"Accept-Language": language}
    result = (
        await admin_client.post(
            "/admin-api/system/dept/post/create",
            json={"name": "", "code": "X" * 65, "sort": 0, "status": 1},
            headers=headers,
        )
    ).json()
    assert result["code"] == 422
    assert result["error"]["fields"] == [
        {"field": "name", "message": required},
        {"field": "code", "message": length},
    ]
    result = (
        await admin_client.post(
            "/admin-api/system/notification/create",
            json={
                "title": "Notice",
                "type": 1,
                "userType": 1,
                "channels": ["INTERNAL", "INTERNAL"],
                "content": "Content",
                "publisher": "Publisher",
                "status": 1,
            },
            headers=headers,
        )
    ).json()
    assert result["code"] == 422
    assert result["error"]["fields"] == [{"field": "channels", "message": duplicate}]
    result = (
        await admin_client.get(
            "/admin-api/system/user/simple-list-by-ids",
            params=[("ids", str(n)) for n in range(1, 102)],
            headers=headers,
        )
    ).json()
    assert result["code"] == 400
    assert result["message"] == limit
