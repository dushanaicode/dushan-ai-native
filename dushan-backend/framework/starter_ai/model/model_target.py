from pydantic import Field, SecretStr

from framework.starter_ai.model.contract_dto import ContractDTO


class ModelTarget(ContractDTO):
    protocol: str
    base_url: str
    remote_name: str
    context_tokens: int = Field(ge=4096, le=2097152)
    output_tokens: int = Field(ge=64, le=8192)
    credential: SecretStr = Field(exclude=True, repr=False)
