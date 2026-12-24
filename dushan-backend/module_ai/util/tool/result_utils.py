from collections import defaultdict
from collections.abc import Iterable

from fastapi.routing import APIRoute
from pydantic import JsonValue

from framework.starter_ai.public import AiErrorCodes, AiException, ToolResult
from module_ai.controller.admin.tool.vo.route_resp_vo import RouteRespVO
from module_ai.framework.tool.field_values import FieldValues


class ResultUtils:
    """只授权序列化后的叶子路径。动态对象或递归引用不授予通配读取。"""

    @staticmethod
    def fields(route: APIRoute, schema: dict, sensitive: tuple[str, ...]) -> dict[str, dict]:
        include = route.response_model_include
        exclude = route.response_model_exclude
        if (
            "data" in sensitive
            or not schema
            or include is not None
            and "data" not in include
            or isinstance(exclude, set)
            and "data" in exclude
            or isinstance(exclude, dict)
            and exclude.get("data") is True
        ):
            return {"@success": {}}

        # FastAPI 的 include/exclude 用 Python 字段名，授权始终用响应的线名。
        source_names = {}
        if route.response_model_by_alias and (include is not None or exclude is not None):
            original = route.response_model.model_json_schema(mode="serialization", by_alias=False)
            for ref, model in schema["$defs"].items():
                if "properties" in model:
                    source_names[id(model)] = dict(
                        zip(model["properties"], original["$defs"][ref]["properties"], strict=True)
                    )

        def child(rule, key):
            if isinstance(rule, dict):
                return rule.get(key)
            return None

        def walk(
            node, path, include, exclude, seen, description=None
        ) -> Iterable[tuple[str, dict]]:
            if "description" in node:
                description = node["description"]
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[1]
                if name in seen:
                    return
                yield from walk(
                    schema["$defs"][name], path, include, exclude, seen | {name}, description
                )
            elif "anyOf" in node or "oneOf" in node:
                for choice in node["anyOf"] if "anyOf" in node else node["oneOf"]:
                    yield from walk(choice, path, include, exclude, seen, description)
            elif "properties" in node:
                for name, prop in node["properties"].items():
                    if name in sensitive or "." in name or "[" in name:
                        continue
                    field = source_names[id(node)][name] if id(node) in source_names else name
                    if isinstance(include, (set, dict)) and field not in include:
                        continue
                    if (
                        isinstance(exclude, set)
                        and field in exclude
                        or child(exclude, field) is True
                    ):
                        continue
                    yield from walk(
                        prop,
                        f"{path}.{name}" if path else name,
                        child(include, field),
                        child(exclude, field),
                        seen,
                    )
            elif node.get("type") == "array":
                yield from walk(
                    node["items"],
                    path + "[]",
                    child(include, "__all__"),
                    child(exclude, "__all__"),
                    seen,
                    description,
                )
            elif node.get("type") in ("string", "number", "integer", "boolean"):
                yield (path if path else "$"), {**node, "description": description}

        leaves = dict(
            walk(
                schema["properties"]["data"],
                "",
                child(include, "data"),
                child(exclude, "data"),
                set(),
            )
        )
        return leaves if leaves else {"@success": {}}

    @staticmethod
    def project(
        data: JsonValue,
        route: RouteRespVO,
        fields: list[str],
        limit: int,
        request_id: str,
        values: FieldValues,
    ) -> ToolResult:
        is_page = isinstance(data, dict) and isinstance(data.get("items"), list)
        selected = set(fields)
        truncated = False
        omitted = {}
        full_text = isinstance(data, dict) and not is_page
        source = data

        def visit(value, path):
            nonlocal truncated
            if isinstance(value, list):
                if len(value) > 20:
                    truncated = True
                    omitted[path if path else "$"] = None
                return [visit(item, path + "[]") for item in value[:20]]
            if not isinstance(value, dict):
                field = path if path else "$"
                if field in selected:
                    if value is not None and field in route.datetime_fields:
                        return values.local_time(value, values.dates)
                    return value
                return None
            result = {}
            if route.exclude_none:
                # 只恢复接口会省略的、已获授权的字段，未授权字段不能推断为空。
                prefix = f"{path}." if path else ""
                for field in fields:
                    if field.startswith(prefix):
                        name = field[len(prefix) :].split(".", 1)[0].removesuffix("[]")
                        if name not in value and name not in route.sensitive_fields:
                            result[name] = None
            for name, item in value.items():
                if name in route.sensitive_fields or "." in name or "[" in name:
                    continue
                key = f"{path}.{name}" if path else name
                if key not in selected and not any(
                    f.startswith((key + ".", key + "[]")) for f in selected
                ):
                    # 只标记结构无法覆盖的内容，不暴露管理员未勾选的字段。
                    if item not in (None, "", [], {}) and not any(
                        f == key or f.startswith((key + ".", key + "[]"))
                        for f in route.selectable_fields
                    ):
                        omitted[key] = None
                    continue
                if (
                    not full_text
                    and name in route.free_text_fields
                    and isinstance(item, str)
                    and len(item) > 256
                ):
                    truncated = True
                    omitted[key] = None
                    continue
                projected = visit(item, key)
                result[name] = projected
                if name.endswith("Fen") and type(projected) is int:
                    yuan = name.removesuffix("Fen") + "Yuan"
                    if yuan in value:
                        raise AiException(AiErrorCodes.TOOL_FAILED)
                    result[yuan] = values.yuan(projected, False)
                if type(projected) is int and key in route.value_keys:
                    label = values.code(route.value_keys[key], projected)
                    if label is not None:
                        result[name + "Text"] = label
            return result

        if "data" in route.sensitive_fields or selected == {"@success"}:
            full_text = False
            data = {"@success": True}
        else:
            data = visit(data, "")
        rows = (
            data["items"]
            if isinstance(data, dict) and isinstance(data.get("items"), list)
            else data
        )
        returned = len(rows) if isinstance(rows, list) else int(data is not None and not is_page)

        def amounts(group):
            sums = defaultdict(int)
            for row in group:
                for key, amount in row.items():
                    if key.endswith("Fen") and type(amount) is int:
                        sums[key[:-3] + "Yuan"] += amount
            return {key: values.yuan(value, False) for key, value in sums.items()}

        while True:
            payload = data
            paths = tuple(omitted)
            if (
                returned >= 2
                and all(isinstance(r, dict) for r in rows)
                and (totals := amounts(rows))
            ):
                totals["count"] = returned
                path = "items" if is_page else "$"
                if path in omitted or (is_page and "total" in data and data["total"] > returned):
                    totals["partial"] = True
                groups = defaultdict(list)
                for row in rows:
                    field = "status" if "status" in row else "state"
                    if field in row:
                        groups[field, row[field]].append(row)
                if groups:
                    totals["byStatus"] = []
                    for (field, status), group in groups.items():
                        text = group[0].get(field + "Text")
                        if text is None and field == "state":
                            text = values.code("ai.option.state", status)
                        totals["byStatus"].append(
                            {
                                "status": status if text is None else text,
                                "count": len(group),
                                **amounts(group),
                            }
                        )
                if is_page:
                    payload = {**data, "totals": totals}
                else:
                    payload = {"items": rows, "totals": totals}
                    # 快照按投影后的记录路径判断明细是否完整。
                    paths = tuple("items" + p if p.startswith("[]") else p for p in omitted)
            result = ToolResult(
                data=payload,
                omitted=paths,
                truncated=truncated,
                returned=returned,
                target_request_id=request_id,
            )
            if len(result.model_dump_json().encode()) <= limit:
                return result
            if full_text:
                full_text = False
                data = visit(source, "")
                continue
            if not isinstance(rows, list) or returned <= 1:
                raise AiException(AiErrorCodes.RESULT_TOO_LARGE)
            rows.pop()
            omitted["items" if is_page else "$"] = None
            returned -= 1
            truncated = True
