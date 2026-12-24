from __future__ import annotations

from framework.common.schemas import BaseDTO


class PasswordPolicyRespDTO(BaseDTO):
    """当前密码策略跨模块响应 DTO。"""

    min_length: int
    max_bytes: int
