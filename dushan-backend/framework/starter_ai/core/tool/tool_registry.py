import json
from collections.abc import Mapping
from itertools import islice
from types import MappingProxyType

from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.limits import Limits
from framework.starter_ai.model.match import Match
from framework.starter_ai.model.model_message import ModelMessage
from framework.starter_ai.model.model_tool import ModelTool
from framework.starter_ai.model.module_count import ModuleCount
from framework.starter_ai.model.search import Search
from framework.starter_ai.model.search_result import SearchResult
from framework.starter_ai.model.tool_spec import ToolSpec


class ToolRegistry:
    """按最近命中排序。保留的接口沿用原名，淘汰的名字永不复用。"""

    def __init__(self, limits: Limits) -> None:
        self._limits = limits
        self._batch = 0
        self._seen: set[str] = set()
        self.misses = 0
        self._tools: Mapping[str, ToolSpec] = MappingProxyType({})
        self._hits: frozenset[str] = frozenset()

    def _retain(self, ranked: Mapping[str, ToolSpec]) -> None:
        allowed = (
            (name, spec)
            for name, spec in ranked.items()
            if self._limits.mode == "read_write" or spec.effect == "read"
        )
        self._tools = MappingProxyType(dict(islice(allowed, 2 * self._limits.tool_limit)))

    def restrict(self, limits: Limits) -> None:
        if limits.tool_limit != self._limits.tool_limit or limits.mode != self._limits.mode:
            if self._batch and self._limits.mode != limits.mode and limits.mode == "read_only":
                # 未列出的名称没有读写标记，降为只读后只能保留已知的读接口。
                self._more = ()
                self._total = sum(
                    name in self._hits and spec.effect == "read"
                    for name, spec in self._tools.items()
                )
            self._limits = limits
            self._retain(self._tools)

    def replace(self, result: SearchResult) -> Mapping[str, ToolSpec]:
        self._batch += 1
        self._more = result.more
        self._total = result.total
        names = {spec.route_key: name for name, spec in self._tools.items()}
        latest = {}
        for i, spec in enumerate(result.specs[: self._limits.tool_limit], 1):
            name = names.setdefault(spec.route_key, f"t{self._batch}_{i}")
            latest[name] = spec
        self._hits = frozenset(latest)
        latest.update((name, spec) for name, spec in self._tools.items() if name not in self._hits)
        self._retain(latest)
        return self._tools

    def resolve(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
        return self._tools[name]

    def has_new(self, search: Search) -> bool:
        return any(match.route_key not in self._seen for match in search.matches)

    def record_search(self, search: Search) -> None:
        # 预算试算可能反复缩小候选，只记最终实际发送的接口。
        self.misses = 0 if self.has_new(search) else self.misses + 1
        self._seen.update(match.route_key for match in search.matches)

    def search_result(
        self, call_id: str, modules: tuple[ModuleCount, ...], tools: tuple[ModelTool, ...]
    ) -> tuple[Search, ModelMessage]:
        matches = []
        summaries = []
        for tool in tools[1:]:
            if tool.name not in self._hits:
                continue
            spec = self.resolve(tool.name)
            matches.append(
                Match(route_key=spec.route_key, summary=spec.summary, effect=spec.effect)
            )
            summaries.append({"name": tool.name, "summary": spec.summary, "effect": spec.effect})
        search = Search(modules=modules, matches=tuple(matches))
        # 输入预算还可能缩小本次实际发送的定义列表。
        sent = {tool.name for tool in tools[1:]}
        omitted = [
            spec.summary
            for name, spec in self._tools.items()
            if name in self._hits and name not in sent
        ]
        payload = {
            "matches": summaries,
            "modules": [m.model_dump() for m in modules],
            "more": list(dict.fromkeys([*omitted, *self._more]))[:20],
            "total": self._total,
        }
        if not self.has_new(search):
            payload["notice"] = "没有新的匹配"
        elif self._total > len(matches) + len(payload["more"]):
            payload["notice"] = "还有匹配的功能没有列出，请换更具体的词再查找"
        content = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return search, ModelMessage(role="tool", content=content, call=None, tool_call_id=call_id)

    def definitions(self, modules: tuple[ModuleCount, ...]) -> tuple[ModelTool, ...]:
        labels = "、".join(f"{m.name}（{m.module}，{m.count}）" for m in modules)
        description = "按中英文子串或标签查找。"
        if modules:
            description += f"当前可用模块为{labels}。"
        else:
            description += "当前没有可用模块。"
        search = ModelTool(
            name="search_tools",
            description=description,
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 64}},
                "required": ["query"],
                "additionalProperties": False,
            },
        )
        return (
            search,
            *(
                ModelTool(
                    name=name,
                    description=f"{spec.summary}（{spec.effect}）",
                    input_schema=spec.input_schema,
                )
                for name, spec in self._tools.items()
            ),
        )
