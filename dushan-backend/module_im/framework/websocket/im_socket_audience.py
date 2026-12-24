from framework.starter_di.public import conditional
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RoutePolicy
from framework.starter_websocket.public import AudienceDefinition, socket_audience
from module_im.config.im_settings import ImSettings
from module_im.definitions.constants.im_constants import ImConstants

IM_POLICY = RoutePolicy(
    domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,)
)

IM_AUDIENCE = AudienceDefinition(
    key="im",
    policy=IM_POLICY,
    send_policy=IM_POLICY,
    workload_capability=None,
    allow_global_targets=False,
)


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "direct")
@socket_audience(IM_AUDIENCE)
class ImSocketAudience:
    """单聊仅允许员工按账号定向投递。"""
