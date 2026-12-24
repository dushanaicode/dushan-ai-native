import ipaddress

from framework.common.exception import IllegalArgumentException
from framework.starter_di.public import (
    Inject,
    service,
)
from module_infra.controller.admin.online.vo.online_info_resp_vo import OnlineInfoRespVO
from module_infra.service.online.online_service import OnlineService
from module_system.api.oauth2.oauth2_session_api import OAuth2SessionApi


@service(interface=OnlineService)
class OnlineServiceImpl(OnlineService):
    sessions: OAuth2SessionApi = Inject()

    async def get_online_list(self, query_object):
        target_ip: str | None = None
        if query_object.ipaddr is not None and query_object.ipaddr != "":
            try:
                target_ip = str(ipaddress.ip_address(query_object.ipaddr))
            except ValueError as error:
                raise IllegalArgumentException(
                    msg="主机 IP 地址格式不正确", message_key="validation.infra.online.ip_invalid"
                ) from error
        rows = await self.sessions.list_sessions()
        return [
            OnlineInfoRespVO(
                token_id=row.family_id,
                user_name=row.username,
                dept_name=row.dept_name,
                ipaddr=row.ipaddr,
                login_location=row.login_location,
                browser=row.browser,
                os=row.os,
                login_time=row.login_time,
            )
            for row in rows
            if (target_ip is None or row.ipaddr == target_ip)
            and (
                not query_object.user_name or query_object.user_name in {row.username, row.nickname}
            )
        ]

    async def force_logout(self, token_id):
        await self.sessions.revoke_session(token_id)
