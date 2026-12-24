from typing import Annotated

from pydantic import ConfigDict, Field

from framework.common.schemas.base_dto import BaseDTO

type Id = Annotated[int, Field(gt=0, le=9223372036854775807)]


type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


type RequestId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


type Count = Annotated[int, Field(ge=0)]


class ContractDTO(BaseDTO):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", hide_input_in_errors=True)
