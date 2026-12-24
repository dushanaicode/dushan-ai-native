from typing import Literal

from pydantic import Field, JsonValue

from framework.common.schemas import BaseVO
from framework.starter_ai.public import Digest, Effect

type MatchMode = Literal["all", "any"]


class RouteRespVO(BaseVO):
    route_key: str
    definition_hash: Digest
    module: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str
    summary: str
    name_en: str | None
    permissions: tuple[str, ...]
    roles: tuple[str, ...]
    scopes: tuple[str, ...]
    permission_mode: MatchMode
    role_mode: MatchMode
    scope_mode: MatchMode
    requires_identity: bool
    realm: str | None
    domain: str | None
    effect: Effect
    selectable_fields: tuple[str, ...]
    exclude_none: bool = Field(exclude=True)
    datetime_fields: frozenset[str] = Field(exclude=True)
    value_keys: dict[str, str] = Field(exclude=True)
    parameter_schema: dict[str, JsonValue] | None
    evaluated: bool
    advice: Literal["recommended", "optional", "not_recommended", "locked"]
    reason_zh: str
    reason_en: str
    sensitive_fields: tuple[str, ...]
    free_text_fields: tuple[str, ...]
    initial_fields: tuple[str, ...]
    tags: tuple[str, ...]
