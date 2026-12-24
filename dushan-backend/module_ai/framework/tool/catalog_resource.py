import json
from collections.abc import Mapping
from importlib.resources import files
from types import MappingProxyType

from framework.starter_di.public import framework
from module_ai.framework.tool.catalog_entry import CatalogEntry


@framework()
class CatalogResource:
    """完整校验后才发布目录，禁止后写的条目覆盖先前的分级。"""

    def load(self) -> Mapping[str, CatalogEntry]:
        path = files("module_ai").joinpath("resources", "tool_catalog.json")
        rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=self._unique_fields)
        if not isinstance(rows, list) or not rows:
            raise ValueError("接口目录必须是非空数组")
        entries = {}
        for row in rows:
            entry = CatalogEntry.model_validate(row)
            key = f"{entry.method} {entry.path}"
            if entry.name_en is None or not entry.name_en.strip():
                raise ValueError(f"接口目录缺少英文名称 {key}")
            if key in entries:
                raise ValueError(f"接口目录重复登记 {key}")
            entries[key] = entry
        resources = {
            entry.resource(entry.path) for entry in entries.values() if entry.effect == "read"
        }
        for key, entry in entries.items():
            if entry.rows is not None and entry.rows.resource not in resources:
                raise ValueError(f"{key} 的 rows 没有对应读接口 {entry.rows.resource}")
            for name, resource in entry.references.items():
                if resource is not None and resource not in resources:
                    raise ValueError(f"{key} 的 references.{name} 没有对应读接口 {resource}")
        return MappingProxyType(entries)

    @staticmethod
    def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("接口分级包含重复属性")
        return fields
