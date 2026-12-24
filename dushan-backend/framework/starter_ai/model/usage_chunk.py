from typing import Literal

from framework.starter_ai.model.token_counts import TokenCounts


class UsageChunk(TokenCounts):
    kind: Literal["usage"]
