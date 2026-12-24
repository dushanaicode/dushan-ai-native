from typing import Literal

from framework.starter_ai.model.contract_dto import ContractDTO


class FinishChunk(ContractDTO):
    """只在收到协议结束帧且结果完整后发出。"""

    kind: Literal["finish"]
    reason: Literal["stop", "tool_calls"]
