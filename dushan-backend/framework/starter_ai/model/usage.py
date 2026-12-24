from typing import Literal

from framework.starter_ai.model.contract_dto import Count
from framework.starter_ai.model.metered_tokens import MeteredTokens

type CallState = Literal["started", "completed", "failed", "cancelled", "unknown"]


class Usage(MeteredTokens):
    state: CallState
    elapsed_ms: Count
    error_code: int | None
