from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Claim:
    """仅本次数据库占用成功后内部传递，不能由请求数据解码。"""

    action_id: int
