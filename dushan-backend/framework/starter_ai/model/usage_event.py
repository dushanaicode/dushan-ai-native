from pydantic import Field

from framework.starter_ai.model.metered_tokens import MeteredTokens


class UsageEvent(MeteredTokens):
    step: int = Field(ge=1)
