from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
)
from framework.starter_web.public import RequestContext
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_service import FileService
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.controller.app.auth.vo.app_auth_login_req_vo import AppAuthLoginReqVO
from module_member.controller.app.auth.vo.app_auth_sms_login_req_vo import AppAuthSmsLoginReqVO
from module_member.controller.app.auth.vo.app_auth_sms_validate_req_vo import (
    AppAuthSmsValidateReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_login_req_vo import (
    AppAuthSocialLoginReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.auth.member_auth_service import MemberAuthService
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.user.member_user_service import MemberUserService
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.logger.login_log_api import LoginLogApi
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
from module_system.api.sms.sms_code_api import SmsCodeApi
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def member_login_sqlite_runtime(tmp_path_factory):
    """启动含真实 DI、Database 与 Infra File 服务的 SQLite 运行时，用于登录/绑定/分群/头像回归。"""
    tmp_path = tmp_path_factory.mktemp("member-login-contracts")
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["expression"]["enabled"] = True
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=931,
        sources=[
            dict(
                name="primary",
                url="sqlite+aiosqlite:///:memory:",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(enabled=True, permission_cache_enabled=False, bizlog_enabled=False)
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    selected_steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name in {"配置绑定", "Loguru 日志", "模块定义与国际化", "数据库资源"}
    )
    app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    async with app.router.lifespan_context(app):
        container = app.state.application_context.container
        with app.state.application_context.execution():
            session_provider = container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: MemberUserDO.metadata.create_all(
                            sync_conn,
                            tables=[
                                MemberUserDO.__table__,
                                MemberIdentityDO.__table__,
                                MemberSegmentDO.__table__,
                                FileConfigDO.__table__,
                                FileDO.__table__,
                                FileContentDO.__table__,
                            ],
                        )
                    )
            finally:
                entry.release()
            yield app, container


@pytest.mark.unit
def test_public_sms_validate_vo_only_allows_anonymous_scenes():
    """公开短信预校验 VO 只允许登录与忘记密码场景，拒绝换绑手机、改密及后台场景。"""
    for allowed_scene in (
        SmsSceneEnum.MEMBER_LOGIN.code,
        SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
    ):
        vo = AppAuthSmsValidateReqVO(mobile="13800138000", code="123456", scene=allowed_scene)
        assert vo.scene == allowed_scene

    for rejected_scene in (
        SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
        SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
        SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
    ):
        with pytest.raises(ValidationError):
            AppAuthSmsValidateReqVO(mobile="13800138000", code="123456", scene=rejected_scene)


@pytest.mark.unit
def test_member_auth_workload_grants_minimal_identity_and_segment_actions():
    """登录工作负载仅补充附带绑定所需的身份读写权限与注册/登录分群失效所需的只读权限。"""
    resources = MemberWorkloadCapabilityProvider.CAPABILITIES["member.auth"]["resources"]
    assert resources["member_identity"] == frozenset({"insert", "select", "update"})
    assert resources["member_segment"] == frozenset({"select"})


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("terminal", [None, "abc", "0", "99"])
async def test_invalid_terminal_rejected_before_login_code_use(
    member_login_sqlite_runtime, monkeypatch, terminal
):
    _, container = member_login_sqlite_runtime
    auth = container.get(MemberAuthService)
    headers = {} if terminal is None else {"terminal": terminal}
    context = SimpleNamespace(connection=SimpleNamespace(headers=headers))
    monkeypatch.setattr(RequestContext, "current", staticmethod(lambda: context))
    use_sms_code = AsyncMock()
    get_social_user = AsyncMock()
    monkeypatch.setattr(container.get(SmsCodeApi), "use_sms_code", use_sms_code)
    monkeypatch.setattr(container.get(SocialUserApi), "get_social_user_by_code", get_social_user)

    with pytest.raises(ServiceException) as sms:
        await auth.sms_login(AppAuthSmsLoginReqVO(mobile="13811110001", code="123456"))
    assert sms.value.error_code is ErrorCodeConstants.AUTH_TERMINAL_INVALID
    use_sms_code.assert_not_called()

    with pytest.raises(ServiceException) as social:
        await auth.social_login(
            AppAuthSocialLoginReqVO(
                type=SocialTypeEnum.WECHAT_MP.code, code="wx-code", state="wx-state"
            )
        )
    assert social.value.error_code is ErrorCodeConstants.AUTH_TERMINAL_INVALID
    get_social_user.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_login_attached_social_bind_syncs_local_identity_and_invalidates_segments(
    member_login_sqlite_runtime, monkeypatch
):
    """密码与短信登录附带社交绑定同步维护本地身份；注册与登录均触发分群缓存失效。"""
    _, container = member_login_sqlite_runtime
    auth_service = container.get(MemberAuthService)
    user_mapper = container.get(MemberUserMapper)
    identity_service = container.get(MemberIdentityService)
    segment_service = container.get(MemberSegmentService)
    sms_code_api = container.get(SmsCodeApi)
    social_user_api = container.get(SocialUserApi)
    oauth2_token_api = container.get(OAuth2TokenApi)
    login_log_api = container.get(LoginLogApi)
    auth_security_api = container.get(AuthSecurityApi)

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-login-1",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "40"}),
            )
        ),
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(
        oauth2_token_api,
        "issue_login_token",
        AsyncMock(
            side_effect=lambda uid, _ut, cid: OAuth2AccessTokenRespDTO(
                user_id=uid,
                user_type=UserTypeEnum.MEMBER.code,
                client_id=cid,
                scopes=[],
                access_token=f"acc-{uid}",
                refresh_token=f"ref-{uid}",
                expires_time=now + timedelta(hours=1),
                refresh_expires_time=now + timedelta(days=1),
            )
        ),
    )
    monkeypatch.setattr(login_log_api, "create_login_log", AsyncMock())
    monkeypatch.setattr(sms_code_api, "use_sms_code", AsyncMock())
    monkeypatch.setattr(auth_security_api, "verify_captcha", AsyncMock(return_value=True))
    monkeypatch.setattr(auth_security_api, "check_login_lock", AsyncMock(return_value=0))
    monkeypatch.setattr(auth_security_api, "record_login_failure", AsyncMock(return_value=0))
    monkeypatch.setattr(auth_security_api, "record_login_success", AsyncMock(return_value=0))

    invalidated: list[tuple[int, ...]] = []

    async def _delete_segments(ids):
        batch = tuple(int(sid) for sid in ids)
        invalidated.append(batch)
        return len(batch)

    monkeypatch.setattr(segment_service.segment_cache_dao, "delete_segments", _delete_segments)

    empty_seg_id = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="全量空规则分群",
            rule_expression=MemberSegmentRuleExpressionVO(),
            status=StatusEnum.ENABLE.code,
        )
    )
    login_seg_id = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="最近登录分群",
            rule_expression=MemberSegmentRuleExpressionVO(
                logical_operator="and",
                conditions=[
                    MemberSegmentConditionVO(field="login_date", operator="is_not_null", value=None)
                ],
            ),
            status=StatusEnum.ENABLE.code,
        )
    )
    point_seg_id = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="积分条件分群",
            rule_expression=MemberSegmentRuleExpressionVO(
                logical_operator="and",
                conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=0)],
            ),
            status=StatusEnum.ENABLE.code,
        )
    )
    invalidated.clear()

    # 1. 短信登录首次注册 + 附带社交绑定：同步写 member_identity，并失效空规则分群与全部启用分群及登录分群
    monkeypatch.setattr(
        social_user_api,
        "bind_social_user",
        AsyncMock(return_value="openid-sms-attach-1"),
    )
    sms_resp = await auth_service.sms_login(
        AppAuthSmsLoginReqVO(
            mobile="13811110001",
            code="123456",
            social_type=SocialTypeEnum.WECHAT_MP.code,
            social_code="wx-code-attach-1",
            social_state="wx-state-attach-1",
        )
    )
    assert sms_resp.openid == "openid-sms-attach-1"
    bound_owner = await identity_service.get_user_id_by_identity(
        MemberIdentityQueryBO(
            identity_type=MemberIdentityTypeEnum.WECHAT.code,
            identifier=f"{SocialTypeEnum.WECHAT_MP.code}:openid-sms-attach-1",
        )
    )
    assert bound_owner == int(sms_resp.user_id)
    all_invalidated = {sid for batch in invalidated for sid in batch}
    assert {empty_seg_id, login_seg_id, point_seg_id}.issubset(all_invalidated)
    invalidated.clear()

    # 2. 既有会员密码登录 + 附带社交绑定（GitHub）：同步写 member_identity，并仅失效 login_date 分群
    user = await user_mapper.select_by_id(int(sms_resp.user_id))
    assert user is not None
    assert user.register_terminal == 40
    hashed = await auth_service.passwords.hash("MemberPass#2026")
    await user_mapper.update_by_id(MemberUserDO(id=user.id, password=hashed))
    monkeypatch.setattr(
        social_user_api,
        "bind_social_user",
        AsyncMock(return_value="openid-pwd-attach-gh"),
    )
    pwd_resp = await auth_service.login(
        AppAuthLoginReqVO(
            mobile="13811110001",
            password="MemberPass#2026",
            social_type=SocialTypeEnum.GITHUB.code,
            social_code="gh-code-1",
            social_state="gh-state-1",
        )
    )
    assert pwd_resp.openid == "openid-pwd-attach-gh"
    gh_owner = await identity_service.get_user_id_by_identity(
        MemberIdentityQueryBO(
            identity_type=MemberIdentityTypeEnum.SOCIAL.code,
            identifier=f"{SocialTypeEnum.GITHUB.code}:openid-pwd-attach-gh",
        )
    )
    assert gh_owner == user.id
    assert invalidated == [(login_seg_id,)]
    invalidated.clear()

    # 3. 社交首次注册：忽略外部头像 URL（avatar=None），并失效含空规则在内的全部启用分群
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_code",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="openid-social-new-1",
                nickname="外链头像新客",
                avatar="https://third-party.example.com/external-avatar.png",
                user_id=None,
            )
        ),
    )
    monkeypatch.setattr(
        social_user_api,
        "bind_authenticated_social_user",
        AsyncMock(return_value="openid-social-new-1"),
    )
    social_resp = await auth_service.social_login(
        AppAuthSocialLoginReqVO(
            type=SocialTypeEnum.WECHAT_MP.code,
            code="wx-social-new",
            state="wx-social-state",
        )
    )
    created_social_user = await user_mapper.select_by_id(int(social_resp.user_id))
    assert created_social_user is not None
    assert created_social_user.register_terminal == 40
    assert created_social_user.avatar is None
    social_invalidated = {sid for batch in invalidated for sid in batch}
    assert {empty_seg_id, login_seg_id, point_seg_id}.issubset(social_invalidated)


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_sms_login_first_write_unique_violation_recovers_verified_mobile_owner(
    member_login_sqlite_runtime, monkeypatch
):
    """短信首登并发建档遇到手机号唯一冲突时，重读并返回已提交的同手机号会员而非暴露 500。"""
    _, container = member_login_sqlite_runtime
    auth_service = container.get(MemberAuthService)
    user_mapper = container.get(MemberUserMapper)
    segment_service = container.get(MemberSegmentService)
    sms_code_api = container.get(SmsCodeApi)
    oauth2_token_api = container.get(OAuth2TokenApi)
    login_log_api = container.get(LoginLogApi)
    monkeypatch.setattr(
        segment_service.segment_cache_dao, "delete_segments", AsyncMock(return_value=0)
    )

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-race-1",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "20"}),
            )
        ),
    )
    existing = MemberUserDO(
        id=8202,
        mobile="13822220002",
        nickname="先提交会员",
        status=StatusEnum.ENABLE.code,
        credential_revision=1,
        point=0,
        experience=0,
        tag_ids=[],
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(sms_code_api, "use_sms_code", AsyncMock())
    monkeypatch.setattr(login_log_api, "create_login_log", AsyncMock())
    monkeypatch.setattr(
        oauth2_token_api,
        "issue_login_token",
        AsyncMock(
            return_value=OAuth2AccessTokenRespDTO(
                user_id=existing.id,
                user_type=UserTypeEnum.MEMBER.code,
                client_id="member",
                scopes=[],
                access_token="acc-race",
                refresh_token="ref-race",
                expires_time=now + timedelta(hours=1),
                refresh_expires_time=now + timedelta(days=1),
            )
        ),
    )

    # 预查时尚未注册，模拟另一请求在本次建号前抢先提交同号会员。
    async def collide_on_insert(mobile, *_args):
        if mobile == existing.mobile:
            await user_mapper.insert(existing)
        raise DatabaseException(DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_user_mobile")

    monkeypatch.setattr(auth_service, "_get_or_create_member_by_mobile", collide_on_insert)
    resp = await auth_service.sms_login(AppAuthSmsLoginReqVO(mobile="13822220002", code="123456"))
    assert int(resp.user_id) == existing.id

    # 若唯一冲突后主库仍查不到该手机号，必须原样上抛异常而非静默返回
    with pytest.raises(DatabaseException) as missing_err:
        await auth_service.sms_login(AppAuthSmsLoginReqVO(mobile="13822229999", code="123456"))
    assert missing_err.value.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_avatar_admission_rejects_spoofed_extension_private_and_oversized_images(
    member_login_sqlite_runtime,
):
    """会员头像更新走真实 FileApi：放行公开合规图片，拒绝伪造扩展名、私有图与超 2 MiB 图片。"""
    _, container = member_login_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    user_service = container.get(MemberUserService)
    file_config_mapper = container.get(FileConfigMapper)
    file_service = container.get(FileService)

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
    )
    cfg = await file_config_mapper.insert(
        FileConfigDO(
            name="会员图片校验DB配置",
            storage=FileStorageEnum.DB.code,
            status=StatusEnum.ENABLE.code,
            master=True,
            config={"domain": "https://img-admission.example.test"},
        )
    )
    from module_infra.definitions.constants.error_code_constants import (
        ErrorCodeConstants as InfraErrorCodeConstants,
    )

    public_png_url = await file_service.create_business_file(
        png_bytes,
        "badge.png",
        FileUploadUsageEnum.PUBLIC_IMAGE,
    )
    # 伪造 .png 扩展名的 HTML 内容在上传阶段即被内容检测拦截，不得登记成图片
    with pytest.raises(ServiceException) as spoof_err:
        await file_service.create_file(
            b"<html><script>alert(1)</script></html>",
            visibility=FileVisibilityEnum.PUBLIC,
            name="fake.png",
            type_hint="image/png",
            config_id=cfg.id,
        )
    assert spoof_err.value.error_code is InfraErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED

    public_txt_url = await file_service.create_file(
        b"plain text content",
        visibility=FileVisibilityEnum.PUBLIC,
        name="note.txt",
        type_hint="text/plain",
        config_id=cfg.id,
    )
    private_png_url = await file_service.create_file(
        png_bytes,
        visibility=FileVisibilityEnum.PRIVATE,
        name="secret.png",
        type_hint="image/png",
        config_id=cfg.id,
    )
    oversized_png_url = await file_service.create_file(
        png_bytes + (b"\x00" * (2 * 1024 * 1024 + 1)),
        visibility=FileVisibilityEnum.PUBLIC,
        name="huge.png",
        type_hint="image/png",
        config_id=cfg.id,
    )

    user = await user_mapper.insert(
        MemberUserDO(
            mobile="13833330003",
            nickname="图片准入会员",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            point=0,
            experience=0,
            tag_ids=[],
        )
    )

    for bad_url in (
        "https://external.example.com/avatar.png",
        public_txt_url,
        private_png_url,
        oversized_png_url,
    ):
        with pytest.raises(ServiceException) as exc:
            await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(avatar=bad_url))
        assert exc.value.error_code is ErrorCodeConstants.USER_AVATAR_INVALID

    await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(avatar=public_png_url))
    refreshed = await user_service.get_user(user.id)
    assert refreshed is not None and refreshed.avatar == public_png_url


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_social_login_first_write_unique_violation_recovers_verified_owner(
    member_login_sqlite_runtime, monkeypatch
):
    """社交首登并发建档撞唯一约束时，经本地身份与权威绑定双核验恢复启用归属，禁用与未核实场景分别拒登或上抛。"""
    _, container = member_login_sqlite_runtime
    auth_service = container.get(MemberAuthService)
    user_mapper = container.get(MemberUserMapper)
    identity_service = container.get(MemberIdentityService)
    segment_service = container.get(MemberSegmentService)
    social_user_api = container.get(SocialUserApi)
    oauth2_token_api = container.get(OAuth2TokenApi)
    login_log_api = container.get(LoginLogApi)

    monkeypatch.setattr(
        segment_service.segment_cache_dao, "delete_segments", AsyncMock(return_value=0)
    )
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-social-race-1",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "20"}),
            )
        ),
    )
    monkeypatch.setattr(login_log_api, "create_login_log", AsyncMock())

    enabled_owner = await user_mapper.insert(
        MemberUserDO(
            nickname="社交先提交启用会员",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            point=0,
            experience=0,
            tag_ids=[],
        )
    )
    disabled_owner = await user_mapper.insert(
        MemberUserDO(
            nickname="社交先提交禁用会员",
            status=StatusEnum.DISABLE.code,
            credential_revision=1,
            point=0,
            experience=0,
            tag_ids=[],
        )
    )
    from module_member.service.identity.bo.member_identity_bind_bo import MemberIdentityBindBO

    await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=enabled_owner.id,
            identity_type=MemberIdentityTypeEnum.WECHAT.code,
            identifier=f"{SocialTypeEnum.WECHAT_MP.code}:oid-race-enabled",
            verified=True,
        )
    )
    await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=disabled_owner.id,
            identity_type=MemberIdentityTypeEnum.WECHAT.code,
            identifier=f"{SocialTypeEnum.WECHAT_MP.code}:oid-race-disabled",
            verified=True,
        )
    )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(
        oauth2_token_api,
        "issue_login_token",
        AsyncMock(
            return_value=OAuth2AccessTokenRespDTO(
                user_id=enabled_owner.id,
                user_type=UserTypeEnum.MEMBER.code,
                client_id="member",
                scopes=[],
                access_token="acc-social-race",
                refresh_token="ref-social-race",
                expires_time=now + timedelta(hours=1),
                refresh_expires_time=now + timedelta(days=1),
            )
        ),
    )
    monkeypatch.setattr(
        auth_service,
        "_create_member_for_social_login",
        AsyncMock(
            side_effect=DatabaseException(
                DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_identity_type_identifier"
            )
        ),
    )

    # 1) 双核验命中启用会员 -> 恢复登录并返回其令牌
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_code",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="oid-race-enabled", nickname="并发甲", avatar=None, user_id=None
            )
        ),
    )
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_user_id",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="oid-race-enabled", nickname="并发甲", avatar=None, user_id=enabled_owner.id
            )
        ),
    )
    resp = await auth_service.social_login(
        AppAuthSocialLoginReqVO(type=SocialTypeEnum.WECHAT_MP.code, code="c-ok", state="s-ok")
    )
    assert int(resp.user_id) == enabled_owner.id

    # 2) 双核验命中禁用会员 -> 拒绝登录报 AUTH_LOGIN_USER_DISABLED
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_code",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="oid-race-disabled", nickname="并发乙", avatar=None, user_id=None
            )
        ),
    )
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_user_id",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="oid-race-disabled",
                nickname="并发乙",
                avatar=None,
                user_id=disabled_owner.id,
            )
        ),
    )
    with pytest.raises(ServiceException) as dis_err:
        await auth_service.social_login(
            AppAuthSocialLoginReqVO(type=SocialTypeEnum.WECHAT_MP.code, code="c-dis", state="s-dis")
        )
    assert dis_err.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED

    # 3) 权威绑定 openid 不匹配或缺失 -> 原样上抛 UNIQUE_VIOLATION
    monkeypatch.setattr(
        social_user_api,
        "get_social_user_by_user_id",
        AsyncMock(return_value=None),
    )
    with pytest.raises(DatabaseException) as unverified_err:
        await auth_service.social_login(
            AppAuthSocialLoginReqVO(
                type=SocialTypeEnum.WECHAT_MP.code, code="c-miss", state="s-miss"
            )
        )
    assert unverified_err.value.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION
