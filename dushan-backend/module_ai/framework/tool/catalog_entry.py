import re
from typing import Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from framework.common.schemas import BaseDTO


class RowSource(BaseDTO):
    resource: str
    id: str = Field(default="id", min_length=1)
    name: str | None = Field(default=None, min_length=1)


class CatalogEntry(BaseDTO):
    """随包分级只读，保留原路由模板及字段名。"""

    model_config = ConfigDict(strict=True, frozen=True, hide_input_in_errors=True)

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(
        pattern=r"^/admin-api/[A-Za-z0-9_-]+(?:/(?:[A-Za-z0-9_-]+|\{[A-Za-z_]\w*(?::[a-z]+)?\}))+$"
    )
    name_en: str | None = Field(min_length=1, max_length=60)
    effect: Literal["read", "write"]
    advice: Literal["recommended", "optional", "not_recommended", "locked"]
    reason_zh: str
    reason_en: str
    sensitive_fields: tuple[str, ...]
    free_text_fields: tuple[str, ...]
    unknown_codes: tuple[int, ...] = Field(default=(), alias="unknownCodes", validate_default=False)

    references: dict[str, str | None] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    result_note: dict[str, str] | None = Field(
        default=None, alias="resultNote", validate_default=False
    )

    rows: RowSource | None = None

    @property
    def row_source(self) -> RowSource | None:
        # 未声明沿用路径资源，显式 null 则禁止作为记录来源。
        if "rows" in self.model_fields_set:
            return self.rows
        return RowSource(resource=self.resource(self.path))

    @staticmethod
    def resource(path: str) -> str:
        return re.sub(r"/\{[^}]+\}", "", path).rsplit("/", 1)[0]

    def validate_references(self, parameters: set[str]) -> None:
        expected = {name for name in parameters if name.endswith(("Id", "Ids"))}
        if expected != self.references.keys():
            fields = sorted(expected ^ self.references.keys())
            raise ValueError(f"{self.method} {self.path} 的 references 与参数不符 {fields}")

    @field_validator("result_note")
    @classmethod
    def validate_note(cls, value: dict[str, str] | None) -> dict[str, str]:
        if (
            value is None
            or value.keys() != {"zh-CN", "en-US"}
            or any(not text.strip() or len(text) > 255 for text in value.values())
        ):
            raise ValueError("回执说明须同时提供中英文，每项 1–255 字")
        return value

    @field_validator("unknown_codes", mode="before")
    @classmethod
    def validate_codes(cls, value: object) -> tuple[int, ...]:
        if not isinstance(value, list) or any(
            type(code) is not int or not 0 < code <= 2147483647 for code in value
        ):
            raise ValueError("未知结果码必须是正整数数组")
        if len(set(value)) != len(value):
            raise ValueError("未知结果码重复")
        return tuple(value)

    @field_validator("sensitive_fields", "free_text_fields", mode="before")
    @classmethod
    def field_names(cls, value: object) -> tuple[str, ...]:
        if not isinstance(value, list) or any(
            not isinstance(name, str) or not name.strip() or name.strip() != name for name in value
        ):
            raise ValueError("字段列表只能包含非空字段名")
        if len(set(value)) != len(value):
            raise ValueError("字段名重复")
        return tuple(value)

    @model_validator(mode="after")
    def check_classification(self) -> Self:
        if not set(self.sensitive_fields).isdisjoint(self.free_text_fields):
            raise ValueError("敏感字段与自由文本字段重叠")
        if "rows" in self.model_fields_set and self.effect != "read":
            raise ValueError("只有读接口可声明 rows")
        if "references" in self.model_fields_set:
            if self.effect != "write":
                raise ValueError("只有写接口可声明 references")
            if any(not key.endswith(("Id", "Ids")) for key in self.references):
                raise ValueError("references 只能登记以 Id 或 Ids 结尾的参数")
        if self.result_note is not None and self.effect != "write":
            raise ValueError("只有写接口可声明回执说明")
        if self.unknown_codes and self.effect != "write":
            raise ValueError("只有写接口可声明未知结果码")
        if self.advice == "recommended" and self.effect != "read":
            raise ValueError("只能推荐只读接口")
        if self.advice in ("locked", "not_recommended") or self.reason_zh or self.reason_en:
            if not self.reason_zh.strip() or not self.reason_en.strip():
                raise ValueError("分级原因须同时提供中英文")
        return self
