from datetime import datetime

from framework.common.schemas import BaseDTO


class OAuth2UserSessionDTO(BaseDTO):
    """指定用户的单个在线会话族。"""

    family_id: str
    device_name: str | None
    client_id: str
    ipaddr: str | None
    login_time: datetime
