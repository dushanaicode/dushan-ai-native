from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

from framework.starter_di.public import service
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(providers=[WorkloadCapabilityProvider])
class MemberWorkloadCapabilityProvider(WorkloadCapabilityProvider):
    """登记会员模块的登录前、撤销与后台任务工作负载能力。"""

    CAPABILITIES: Mapping[str, Mapping[str, Any]] = {
        "member.auth": {
            "source": "member.auth",
            "additional_sources": (),
            "resources": {
                "member_user": frozenset({"insert", "select", "update"}),
                "member_identity": frozenset({"insert", "select", "update"}),
                "member_level": frozenset({"select"}),
                "member_segment": frozenset({"select"}),
                "member_sign_in_config": frozenset({"select"}),
                "system_login_log": frozenset({"insert", "select"}),
                "system_oauth2_client": frozenset({"select"}),
                "system_oauth2_access_token": frozenset({"insert", "select", "update"}),
                "system_oauth2_refresh_token": frozenset({"insert", "select", "update"}),
                "system_social_client": frozenset({"select"}),
                "system_social_user": frozenset({"insert", "select", "update"}),
                "system_social_user_bind": frozenset({"insert", "select", "update"}),
                "system_sms_code": frozenset({"insert", "select", "update"}),
                "system_sms_channel": frozenset({"select"}),
                "system_sms_template": frozenset({"select"}),
                "system_sms_log": frozenset({"insert"}),
            },
        },
        "member.auth.revoke": {
            "source": "member.auth",
            "additional_sources": (),
            "resources": {
                "member_user": frozenset({"select"}),
                "system_login_log": frozenset({"insert", "select"}),
                "system_oauth2_access_token": frozenset({"select", "update"}),
                "system_oauth2_refresh_token": frozenset({"select", "update"}),
            },
        },
        "member.point.expire": {
            "source": "module_member",
            "additional_sources": (),
            "resources": {
                "member_user": frozenset({"select", "update"}),
                "member_point_account": frozenset({"select", "update"}),
                "member_point_record": frozenset({"insert", "select", "update"}),
                "member_segment": frozenset({"select"}),
            },
        },
        "member.user.delete": {
            "source": "module_member",
            "additional_sources": (),
            "resources": {
                "member_user": frozenset({"select", "update"}),
                "im_config": frozenset({"select"}),
                "im_service_session": frozenset({"select", "update"}),
                "im_conversation": frozenset({"select", "update"}),
                "im_service_event": frozenset({"select", "insert"}),
                "im_reception": frozenset({"select", "update"}),
                "member_identity": frozenset({"delete"}),
                "member_address": frozenset({"delete"}),
                "member_segment": frozenset({"select"}),
                "system_oauth2_client": frozenset({"select"}),
                "system_oauth2_access_token": frozenset({"select", "update"}),
                "system_oauth2_refresh_token": frozenset({"select", "update"}),
                "system_social_user": frozenset({"select"}),
                "system_social_user_bind": frozenset({"select", "update"}),
            },
        },
        "member.user.retention.clean": {
            "source": "module_member",
            "additional_sources": (),
            "resources": {
                "member_config": frozenset({"select"}),
                "im_service_session": frozenset({"select"}),
                "im_service_event": frozenset({"select", "update"}),
                "im_message": frozenset({"select", "delete"}),
                "member_user": frozenset({"select"}),
                "system_login_log": frozenset({"select", "delete"}),
                "system_sms_code": frozenset({"select", "delete"}),
                "system_sms_log": frozenset({"select", "delete"}),
                "system_oauth2_access_token": frozenset({"select", "delete"}),
                "system_oauth2_refresh_token": frozenset({"select", "delete"}),
                "system_oauth2_code": frozenset({"select", "delete"}),
                "system_oauth2_approve": frozenset({"select", "delete"}),
                "system_notification_message": frozenset({"select", "delete"}),
                "system_social_user_bind": frozenset({"select", "delete"}),
                "system_social_user": frozenset({"select", "delete"}),
                "infra_api_access_log": frozenset({"select", "delete"}),
                "infra_api_error_log": frozenset({"select", "delete"}),
            },
        },
        "member.segment.calculate": {
            "source": "module_member",
            "additional_sources": (),
            "resources": {
                "member_user": frozenset({"select"}),
                "member_segment": frozenset({"select", "update"}),
            },
        },
    }
    ADDITIONAL_SOURCES: Mapping[str, tuple[str, ...]] = {
        "system.sms.send": ("member.auth",),
    }

    @override
    def capabilities(self) -> Mapping[str, Mapping[str, Any]]:
        """返回会员模块的工作负载能力声明。"""
        return self.CAPABILITIES

    @override
    def protected_resources(self) -> frozenset[str]:
        """会员表均声明为公开模型，不新增受部门数据权限保护的表。"""
        return frozenset()

    @override
    def additional_capability_sources(self) -> Mapping[str, tuple[str, ...]]:
        """允许会员认证来源触发异步短信投递能力。"""
        return self.ADDITIONAL_SOURCES
