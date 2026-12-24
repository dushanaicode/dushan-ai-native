import json
import re
import secrets
from datetime import datetime
from hashlib import sha256
from typing import NoReturn
from uuid import uuid4

import httpx
from fastapi.params import Form
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError, create_model
from pydantic_core import to_jsonable_python

from framework.common.dates.date_utils import DateUtils
from framework.common.exception import FieldError, GlobalErrorCodeConstants, ServiceException
from framework.starter_ai.public import NormalizedCall, ToolSpec
from framework.starter_web.public import ValidationErrorMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


class ArgumentUtils:
    """以原 VO 为校验器。仅把 FastAPI 的散列参数组装成按线名校验的对象。"""

    def __init__(self, route: APIRoute):
        dep = route.dependant
        if dep.header_params or dep.cookie_params or len(dep.body_params) > 1:
            raise ServiceException(Errors.UNSUPPORTED_ROUTE)
        fields = {}
        for part, params in (("path", dep.path_params), ("query", dep.query_params)):
            if not params:
                continue
            annotation = params[0].field_info.annotation
            if (
                len(params) == 1
                and isinstance(annotation, type)
                and issubclass(annotation, BaseModel)
            ):
                fields[part] = (annotation, ...)
                continue
            definitions = {
                param.alias: (
                    param.field_info.rebuild_annotation(),
                    ... if param.field_info.is_required() else param.field_info.default,
                )
                for param in params
            }
            if len(definitions) != len(params):
                raise ServiceException(Errors.UNSUPPORTED_ROUTE)
            fields[part] = (
                create_model(part.title(), __config__=ConfigDict(extra="forbid"), **definitions),
                ...,
            )
        if dep.body_params:
            body = dep.body_params[0].field_info
            if isinstance(body, Form) or body.embed or body.media_type != "application/json":
                raise ServiceException(Errors.UNSUPPORTED_ROUTE)
            fields["body"] = (body.rebuild_annotation(), ...)
        self.model = create_model(
            "Arguments", __config__=ConfigDict(extra="forbid", hide_input_in_errors=True), **fields
        )
        schema = self.model.model_json_schema(by_alias=True, mode="validation")
        # 定义摘要始终绑定原始默认值。
        self.input_hash = self.digest(schema)
        self._clean(schema)
        self.definitions = schema.pop("$defs") if "$defs" in schema else {}
        self.parameter_names: set[str] = set()
        for part, node in schema["properties"].items():
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[1]
                node = self.definitions[name]
                schema["properties"][part] = node
            if part == "body":
                choices = node["oneOf"] if "discriminator" in node else node.get("anyOf", [node])
                for choice in choices:
                    branch = self._resolve(choice)
                    if branch.get("type") != "object":
                        raise ServiceException(Errors.UNSUPPORTED_ROUTE)
                    self.parameter_names.update(branch["properties"])
                continue
            props = node["properties"]
            self.parameter_names.update(props)
            for prop in props.values():
                if "anyOf" in prop:
                    choices = [v for v in prop["anyOf"] if v.get("type") != "null"]
                    if len(choices) == 1:
                        prop.update(choices[0])
                        del prop["anyOf"]
                if prop.get("type") == "object" or (part == "path" and prop.get("type") == "array"):
                    raise ServiceException(Errors.UNSUPPORTED_ROUTE)
            if {"page", "pageSize"} <= props.keys():
                node["required"] = list(
                    dict.fromkeys([*node.get("required", []), "page", "pageSize"])
                )
                size = props["pageSize"]
                size.pop("description", None)
                size["maximum"] = min(size["maximum"], 20) if "maximum" in size else 20
        # 根模型已经展开，仅保留仍被引用的局部定义。
        refs = {ref.rsplit("/", 1)[1] for ref in self._refs(schema)}
        used = {}
        while refs:
            key = refs.pop()
            used[key] = self.definitions[key]
            refs.update(
                ref.rsplit("/", 1)[1]
                for ref in self._refs(used[key])
                if ref.rsplit("/", 1)[1] not in used
            )
        if used:
            schema["$defs"] = used
        self.schema = schema

    @classmethod
    def _refs(cls, value):
        if isinstance(value, dict):
            if "$ref" in value:
                yield value["$ref"]
            for child in value.values():
                yield from cls._refs(child)
        elif isinstance(value, list):
            for child in value:
                yield from cls._refs(child)

    @classmethod
    def _clean(cls, node: dict) -> None:
        if node.get("writeOnly") or node.get("format") in ("password", "binary"):
            raise ServiceException(Errors.UNSUPPORTED_ROUTE)
        # 只有可能命中编号核对的字符串默认值需要随字段定义保留。
        if not isinstance(node.get("default"), str) or not cls.looks_like_identifier(
            node["default"]
        ):
            node.pop("default", None)
        for key in ("title", "examples", "example"):
            node.pop(key, None)
        if "description" in node and re.search(r"<[^>]*>|https?://", node["description"]):
            del node["description"]
        for key in ("properties", "$defs"):
            if key in node:
                for child in node[key].values():
                    cls._clean(child)
        for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
            if key in node:
                for child in node[key]:
                    cls._clean(child)
        for key in ("items", "additionalProperties"):
            if isinstance(node.get(key), dict):
                cls._clean(node[key])

    _uuid4_pattern = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    _hex_pattern = r"^[0-9A-F]{32}$"

    @staticmethod
    def body_variants(schema: dict) -> list[dict]:
        """只展开请求体最外层分支，保留各分支的字段边界。"""
        body = schema["properties"]["body"]
        choices = body["oneOf"] if "discriminator" in body else body.get("anyOf", [body])
        return [
            schema["$defs"][item["$ref"].rsplit("/", 1)[1]] if "$ref" in item else item
            for item in choices
        ]

    @classmethod
    def generated_fields(cls, body: dict) -> dict[str, str]:
        return {
            name: cls._uuid4_pattern if name == "bizId" else prop["pattern"]
            for name, prop in body["properties"].items()
            if prop.get("type") == "string"
            and (
                prop.get("pattern") in (cls._uuid4_pattern, cls._hex_pattern)
                or (name == "bizId" and "required" in body and name in body["required"])
            )
        }

    def prepare_arguments(
        self, spec: ToolSpec, arguments: dict[str, JsonValue], dates: DateUtils
    ) -> dict[str, JsonValue]:
        values = self.utc_arguments(arguments, dates)
        body = values.get("body")
        if (
            spec.effect == "write"
            and "body" in self.schema["properties"]
            and isinstance(body, dict)
        ):
            # 唯有模型入口生成。核对封存参数时始终走原始 VO。
            for variant in self.body_variants(self.schema):
                if body.keys() & self.generated_fields(variant).keys():
                    self.invalid("body", "extra_field")
            branch = self.branch(self.schema["properties"]["body"], body, self.definitions)
            if "properties" in branch:
                for name, pattern in self.generated_fields(branch).items():
                    body[name] = (
                        str(uuid4())
                        if pattern == self._uuid4_pattern
                        else secrets.token_hex(16).upper()
                    )
        return values

    @staticmethod
    def looks_like_identifier(value: str) -> bool:
        return (
            len(value) >= 4
            and any(c.isdigit() for c in value)
            and not re.search(r"[\s:#\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]", value)
            and not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?|[+-]?(?:\d+\.\d*|\.\d+)", value)
        )

    @staticmethod
    def encode(value: object) -> bytes:
        return json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")

    @classmethod
    def digest(cls, value: object) -> str:
        return sha256(cls.encode(value)).hexdigest()

    @staticmethod
    def invalid(path: str, kind: str, *args: str) -> NoReturn:
        raise ServiceException(
            GlobalErrorCodeConstants.VALIDATION_ERROR,
            field_errors=(
                FieldError(
                    field=path, message=kind, message_key=f"validation.{kind}", format_args=args
                ),
            ),
        ) from None

    def _validate(self, args: dict) -> BaseModel:
        try:
            return self.model.model_validate(args, by_alias=True, by_name=False)
        except ValidationError as exc:
            fields = tuple(
                self._public_error(error)
                for error in exc.errors(include_url=False, include_input=False)[:5]
            )
            raise ServiceException(
                GlobalErrorCodeConstants.VALIDATION_ERROR, field_errors=fields
            ) from None

    def _public_error(self, error: dict) -> FieldError:
        # 未声明的键、动态字典键或联合类型分支名不能作为字段路径返回。
        path = ""
        node = self.schema
        for part in error["loc"]:
            if isinstance(part, int):
                path += f"[{part}]"
                node = self._resolve(node.get("items", {}))
            elif part in node.get("properties", {}):
                path = f"{path}.{part}" if path else part
                node = self._resolve(node["properties"][part])
            else:
                break
        # 只传递 HTTP 映射的公开文案键和格式参数。普通 ValueError 没有受控键。
        if error["type"] == "value_error":
            error["type"] = "invalid_value"
        arguments = ()

        def keep_key(key, _message, args):
            nonlocal arguments
            if args is not None:
                arguments = tuple(str(v) for v in args)
            return key

        (mapped,) = ValidationErrorMapper.map([error], keep_key).fields
        return FieldError(
            field=path if path else "arguments",
            message=mapped.message,
            message_key=mapped.message,
            format_args=arguments,
        )

    def _resolve(self, node: dict) -> dict:
        if "$ref" in node:
            return self.definitions[node["$ref"].rsplit("/", 1)[1]]
        return node

    @staticmethod
    def branch(node: dict, value: JsonValue, definitions: dict) -> dict:
        """按参数结构选取对应的对象或可空分支，未知输入仍交原 VO 校验。"""

        def resolve(schema):
            if "$ref" in schema:
                return definitions[schema["$ref"].rsplit("/", 1)[1]]
            return schema

        node = resolve(node)
        if "discriminator" in node and isinstance(value, dict):
            discriminator = node["discriminator"]
            tag = value.get(discriminator["propertyName"])
            if isinstance(tag, str) and tag in discriminator["mapping"]:
                return definitions[discriminator["mapping"][tag].rsplit("/", 1)[1]]
        if "anyOf" in node:
            for choice in node["anyOf"]:
                candidate = resolve(choice)
                if (
                    isinstance(value, dict)
                    and not value.keys() <= candidate.get("properties", {}).keys()
                ):
                    continue
                if candidate.get("type") != "null":
                    return candidate
        return node

    @staticmethod
    def map_times(data, schema: dict, definitions: dict, transform):
        """沿声明的路径处理时间，日历日期和无结构 JSON 保持原样。"""

        def convert(value, node, path, endpoint=None):
            node = ArgumentUtils.branch(node, value, definitions)
            if value is None:
                return None
            if node.get("format") == "date-time":
                return transform(value, path, endpoint)
            if isinstance(value, dict) and "properties" in node:
                props = node["properties"]
                return {
                    key: convert(item, props[key], f"{path}.{key}" if path else key)
                    if key in props
                    else item
                    for key, item in value.items()
                }
            if isinstance(value, list):
                if "prefixItems" in node and len(value) == len(node["prefixItems"]):
                    pair = len(value) == 2 and all(
                        item.get("format") == "date-time" for item in node["prefixItems"]
                    )
                    return [
                        convert(item, node["prefixItems"][i], f"{path}[{i}]", i if pair else None)
                        for i, item in enumerate(value)
                    ]
                if "items" in node:
                    return [
                        convert(item, node["items"], f"{path}[{i}]") for i, item in enumerate(value)
                    ]
            return value

        return convert(data, schema, "")

    def utc_arguments(
        self, arguments: dict[str, JsonValue], dates: DateUtils
    ) -> dict[str, JsonValue]:
        """只在准备调用时解释模型填写的本地时刻，封存后沿用接口的 UTC 约定。"""

        def to_utc(value, path, endpoint):
            if not isinstance(value, str):
                self.invalid(path, "local_time")
            if endpoint is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                value += " 00:00:00" if endpoint == 0 else " 23:59:59"
            if not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", value):
                self.invalid(path, "local_time")
            try:
                return dates.to_utc(datetime.fromisoformat(value)).replace(tzinfo=None).isoformat()
            except (ValueError, OverflowError):
                self.invalid(path, "local_time")

        return self.map_times(arguments, self.schema, self.definitions, to_utc)

    def _wire(self, value, node: dict) -> JsonValue:
        """依据验证 schema 恢复字符串编号，包括嵌套 VO 和集合中的编号。"""
        if value is None:
            return None
        node = self.branch(node, value, self.definitions)
        if isinstance(value, dict) and "properties" in node:
            return {key: self._wire(item, node["properties"][key]) for key, item in value.items()}
        if isinstance(value, list) and "items" in node:
            items = [self._wire(item, node["items"]) for item in value]
            if node.get("uniqueItems") is True:
                items.sort(key=self.encode)
            return items
        if type(value) is int and node.get("type") == "string":
            return str(value)
        return value

    def normalize(self, spec: ToolSpec, arguments: dict[str, JsonValue]) -> NormalizedCall:
        model = self._validate(arguments)
        values = model.model_dump(by_alias=True, mode="json", exclude_unset=True)
        if "query" in values:
            # 时间区间是合法输入，原 VO 用 exclude=True 防止把筛选条件写入实体。
            for name, field in type(model.query).model_fields.items():
                if field.exclude and name in model.query.model_fields_set:
                    alias = field.alias if field.alias is not None else name
                    values["query"][alias] = to_jsonable_python(getattr(model.query, name))
        wire = self._wire(values, self.schema)
        path = wire["path"] if "path" in wire else {}
        query = wire["query"] if "query" in wire else {}
        body = wire["body"] if "body" in wire else None
        for name, value in path.items():
            if (
                type(value) not in (str, int)
                or not re.fullmatch(r"[\w.~-]+", str(value))
                or value in (".", "..")
            ):
                self.invalid(f"path.{name}", "invalid_format")
        if (
            "query" in wire
            and {"page", "pageSize"} <= self.schema["properties"]["query"]["properties"].keys()
        ):
            for name in ("page", "pageSize"):
                if name not in query:
                    self.invalid(f"query.{name}", "required")
                if type(arguments["query"][name]) is not int:
                    self.invalid(f"query.{name}", "invalid_type")
            if query["pageSize"] > 20:
                self.invalid("query.pageSize", "less_than_equal", "20")
        for name, value in query.items():
            values = value if isinstance(value, list) else [value]
            if not values or any(item is None or isinstance(item, (list, dict)) for item in values):
                self.invalid(f"query.{name}", "invalid_type")
        params = httpx.QueryParams(query)
        decoded = dict(wire)
        if "path" in wire:
            decoded["path"] = {k: str(v) for k, v in path.items()}
        if "query" in wire:
            decoded["query"] = {
                k: params.get_list(k) if isinstance(v, list) else params[k]
                for k, v in query.items()
            }
        restored = self._validate(decoded)
        if restored != model or restored.model_dump(exclude_unset=True) != model.model_dump(
            exclude_unset=True
        ):
            self.invalid("arguments", "invalid_value")
        return NormalizedCall(
            route_key=spec.route_key,
            definition_hash=spec.definition_hash,
            path=path,
            query=query,
            body=body,
        )
