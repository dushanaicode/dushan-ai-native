from pydantic import Field, JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO

type NameSource = tuple[str, str] | None


class PreviewSnapshot(ContractDTO):
    # 目标和每个关联参数各自按输入顺序保存名称，保留来源字段供历史过滤。
    names: tuple[NameSource, ...] = Field(repr=False)
    related: dict[str, tuple[NameSource, ...]] = Field(repr=False)
    removed: dict[str, dict[str, NameSource]] = Field(repr=False)
    current: dict[str, JsonValue] = Field(repr=False)
    current_names: dict[str, str] = Field(repr=False)
    unread: tuple[str, ...]
    unchanged: tuple[str, ...]
