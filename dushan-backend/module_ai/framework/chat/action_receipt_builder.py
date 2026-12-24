import base64
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from functools import cached_property

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import JsonValue

from framework.common.dates.date_utils import DateUtils
from framework.common.exception import ServiceException
from framework.starter_ai.public import (
    ActionTarget,
    AiSettings,
    PreparedCall,
    PreviewField,
    PreviewSnapshot,
    Proposal,
    ReadRecord,
    Receipt,
    Turn,
)
from framework.starter_di.public import Inject, framework
from framework.starter_i18n.public import I18nTranslator
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.chat.error_text import ErrorText
from module_ai.framework.tool.catalog_entry import CatalogEntry
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.framework.tool.field_values import FieldValues
from module_ai.util.tool.argument_utils import ArgumentUtils


@framework()
class ActionReceiptBuilder:
    """确认窗和模型历史使用同一份已封存的提案、预览与回执状态。"""

    settings: AiSettings = Inject()
    translator: I18nTranslator = Inject()
    errors: ErrorText = Inject()
    dates: DateUtils = Inject()
    resource: CatalogResource = Inject()

    @staticmethod
    def verify(call: PreparedCall) -> None:
        cmd = call.normalized
        if (
            call.spec.effect != "write"
            or cmd.route_key != call.spec.route_key
            or cmd.definition_hash != call.spec.definition_hash
            or ArgumentUtils.digest(cmd.model_dump(by_alias=True)) != call.argument_hash
        ):
            raise ServiceException(Errors.ACTION_MISMATCH)

    def cipher(self, row: AiActionDO) -> tuple[AESGCM, bytes]:
        keys = self.settings.master_keys
        if keys is None or row.args_kid not in keys:
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        aad = json.dumps(
            [
                "ai.action",
                row.id,
                row.user_id,
                row.family_hash,
                row.message_id,
                row.args_kid,
                row.argument_hash,
                row.policy_version,
                row.route_key,
                row.definition_hash,
                row.expires_at.isoformat(timespec="seconds"),
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        return AESGCM(base64.b64decode(keys[row.args_kid].get_secret_value(), validate=True)), aad

    def decode(self, row: AiActionDO) -> PreparedCall:
        cipher, aad = self.cipher(row)
        try:
            sealed = base64.b64decode(row.args_cipher, validate=True)
            data = cipher.decrypt(sealed[:12], sealed[12:], aad)
            call = PreparedCall.model_validate_json(data)
        except (InvalidTag, ValueError):
            raise ServiceException(Errors.ACTION_MISMATCH) from None
        self.verify(call)
        return call

    _target_limit = 20
    _name_fields = (
        "name",
        "title",
        "nickname",
        "displayName",
        "entryNo",
        "orderNo",
        "code",
        "label",
        "username",
    )

    @staticmethod
    def _identifier(value: JsonValue) -> str | None:
        if type(value) in (str, int) and re.fullmatch(r"[0-9]{1,19}", str(value)):
            return str(value)
        return None

    @classmethod
    def _identifiers(cls, name: str, value: JsonValue) -> list[str]:
        if name not in ("id", "ids") and not name.endswith(("Id", "Ids")):
            return []
        values = value if isinstance(value, list) else [value]
        return [item for raw in values if (item := cls._identifier(raw)) is not None]

    @staticmethod
    def _first_name(
        record: Mapping[str, JsonValue], fields: Iterable[str]
    ) -> tuple[str, str] | None:
        for field in fields:
            text = record.get(field)
            if isinstance(text, str) and text.strip():
                return field, text
        return None

    @classmethod
    def _paired_name(cls, record: Mapping[str, JsonValue], field: str) -> tuple[str, str] | None:
        prefix = field.removesuffix("Id")
        return cls._first_name(
            record, (prefix + suffix for suffix in ("Name", "Nickname", "Title"))
        )

    @staticmethod
    def _records(data: JsonValue) -> Iterator[tuple[str, dict[str, JsonValue]]]:
        def tree(record: JsonValue, prefix: str):
            if isinstance(record, dict):
                yield prefix, record
                children = record.get("children")
                if isinstance(children, list):
                    for child in children:
                        yield from tree(child, prefix + "children[].")

        prefix = "[]."
        if isinstance(data, dict):
            yield from tree(data, "")
            data = data.get("items")
            prefix = "items[]."
        if isinstance(data, list):
            for record in data:
                yield from tree(record, prefix)

    @staticmethod
    def _item_list(old: JsonValue, new: JsonValue) -> bool:
        return (
            isinstance(old, list)
            and isinstance(new, list)
            and bool(old or new)
            and all(isinstance(item, dict) and "id" in item for item in (*old, *new))
        )

    @classmethod
    def _item_name(cls, item: dict) -> str:
        name = cls._first_name(item, cls._name_fields)
        if name is not None:
            return name[1]
        if "specs" in item:
            labels = [spec["valueName"] for spec in item["specs"] if spec.get("valueName")]
            if labels:
                return " / ".join(labels)
        return f"#{item['id']}"

    @classmethod
    def _fully_read(cls, old: JsonValue, new: JsonValue) -> bool:
        if isinstance(old, dict) and isinstance(new, dict):
            return all(k in old and cls._fully_read(old[k], v) for k, v in new.items())
        if isinstance(old, list) and isinstance(new, list):
            if new and all(isinstance(item, dict) and "id" in item for item in new):
                if any("id" not in item for item in old):
                    return False
                previous = {str(item["id"]): item for item in old}
                return all(
                    cls._fully_read(previous[str(item["id"])], item)
                    for item in new
                    if str(item["id"]) in previous
                )
            return all(cls._fully_read(a, b) for a, b in zip(old, new, strict=False))
        return True

    @classmethod
    def _same_value(cls, identifier: bool, old: JsonValue, new: JsonValue) -> bool:
        if isinstance(old, dict) and isinstance(new, dict):
            return all(
                name in old
                and cls._same_value(name == "id" or name.endswith(("Id", "Ids")), old[name], item)
                for name, item in new.items()
            )
        if cls._item_list(old, new):
            previous = {str(item["id"]): item for item in old}
            return len(old) == len(new) and all(
                str(item["id"]) in previous
                and cls._same_value(False, previous[str(item["id"])], item)
                for item in new
            )
        if isinstance(old, list) and isinstance(new, list):
            return len(old) == len(new) and all(
                cls._same_value(identifier, a, b) for a, b in zip(old, new, strict=True)
            )
        if identifier and cls._identifier(old) is not None and cls._identifier(new) is not None:
            return str(old) == str(new)
        return ArgumentUtils.encode(old) == ArgumentUtils.encode(new)

    @classmethod
    def _submitted_fields(cls, old: JsonValue, new: JsonValue) -> JsonValue:
        """只保留写入键和展示该键所需的同项配对名称。"""
        if isinstance(old, dict) and isinstance(new, dict):
            result = {}
            for name, value in new.items():
                if name in old:
                    result[name] = cls._submitted_fields(old[name], value)
                    if name.endswith("Id"):
                        pair = cls._paired_name(old, name)
                        if pair is not None:
                            result[name[:-2] + "Name"] = pair[1]
            return result
        if cls._item_list(old, new):
            submitted = {str(item["id"]): item for item in new if item["id"] is not None}
            snapshots = []
            for item in old:
                key = str(item["id"])
                entry = (
                    cls._submitted_fields(item, submitted[key])
                    if key in submitted
                    else {"id": item["id"]}
                )
                entry["name"] = cls._item_name(item)
                snapshots.append(entry)
            return snapshots
        if isinstance(old, list) and isinstance(new, list):
            return [
                cls._submitted_fields(item, new[i]) if i < len(new) else item
                for i, item in enumerate(old)
            ]
        return old

    def _parameters(self, call: PreparedCall):
        cmd = call.normalized
        schema = call.spec.input_schema
        definitions = schema.get("$defs", {})
        for section, fields in (("path", cmd.path), ("query", cmd.query), ("body", cmd.body)):
            if not fields:
                continue
            if section == "body":
                # 程序生成的防重复编号只在封存参数内，不属于员工提交的业务内容。
                visible = {
                    name
                    for branch in ArgumentUtils.body_variants(schema)
                    for name in branch["properties"]
                }
                fields = {k: v for k, v in fields.items() if k in visible}
            node = ArgumentUtils.branch(schema["properties"][section], fields, definitions)
            props = node["properties"]
            local = ArgumentUtils.map_times(
                fields,
                node,
                definitions,
                lambda v, _path, _endpoint: FieldValues.local_time(v, self.dates),
            )
            for name, value in fields.items():
                prop = props[name]
                resolved = ArgumentUtils.branch(prop, value, definitions)
                yield f"{section}.{name}", name, value, local[name], {**resolved, **prop}

    def unread_overwrites(self, call: PreparedCall) -> tuple[str, str]:
        if not call.normalized.route_key.endswith(
            ("/update", "/assign-user-role", "/assign-role-menu", "/assign-role-data-scope")
        ):
            return "", ""
        locale = FieldValues.language(self.translator)
        clears = []
        lists = []
        for key, name, value, _, prop in self._parameters(call):
            if name in FieldValues.technical or key in call.snapshot.current:
                continue
            if isinstance(value, (dict, list)):
                lists.append(
                    (FieldValues.label(self.translator.catalog, locale, name, prop), value)
                )
            elif value is None or value == "":
                clears.append(FieldValues.label(self.translator.catalog, locale, name, prop))
        separator = "、" if locale == "zh-CN" else ", "
        # 同时清空多个字段时仍一次列出全部空值，包括空列表。
        if clears:
            clears.extend(label for label, value in lists if not value)
        return separator.join(clears), separator.join(label for label, _ in lists)

    def unverified_fields(
        self, turn: Turn, call: PreparedCall, reads: tuple[ReadRecord, ...]
    ) -> str:
        """仅核对编号形态的字符串。拒绝原因只取定义里的业务名称。"""

        def normalize(text: str) -> str:
            return re.sub(r"[\s_\-‐]", "", unicodedata.normalize("NFKC", text)).lower()

        sources = [normalize(turn.text)]
        sources.extend(normalize(message.text) for message in turn.history)
        sources.extend(normalize(json.dumps(read.data, ensure_ascii=False)) for read in reads)
        locale = FieldValues.language(self.translator)
        definitions = call.spec.input_schema.get("$defs", {})
        missing: dict[str, None] = {}

        def visit(name: str, value: JsonValue, prop: dict, label_name: str):
            if name in FieldValues.technical or name.endswith(("Id", "Ids")):
                return
            node = {**ArgumentUtils.branch(prop, value, definitions), **prop}
            if any(k in node for k in ("enum", "const", "format")) or (
                "default" in node and node["default"] == value
            ):
                return
            if isinstance(value, dict):
                props = node.get("properties", {})
                extra = node.get("additionalProperties")
                for child, item in value.items():
                    if child in props:
                        visit(child, item, props[child], child)
                    else:
                        # 自由 JSON 的键来自输入，提示只引用已声明的父字段名。
                        visit(child, item, extra if isinstance(extra, dict) else {}, label_name)
            elif isinstance(value, list):
                prefix = node.get("prefixItems", [])
                for i, item in enumerate(value):
                    schema = prefix[i] if i < len(prefix) else node.get("items", {})
                    visit(name, item, schema, label_name)
            elif isinstance(value, str) and ArgumentUtils.looks_like_identifier(value):
                token = normalize(value)
                if not any(token in source for source in sources):
                    label = FieldValues.label(self.translator.catalog, locale, label_name, node)
                    missing[label] = None

        for _, name, value, _, prop in self._parameters(call):
            visit(name, value, prop, name)
        return ("、" if locale == "zh-CN" else ", ").join(missing)

    @staticmethod
    def unchanged_update(call: PreparedCall) -> bool:
        cmd = call.normalized
        if not cmd.route_key.endswith("/update"):
            return False
        business = {
            f"{section}.{name}"
            for section, fields in (("path", cmd.path), ("query", cmd.query), ("body", cmd.body))
            if fields is not None
            for name in fields
            if name not in FieldValues.technical
        }
        return bool(business) and business.issubset(call.snapshot.unchanged)

    def unread_target(self, call: PreparedCall, reads: tuple[ReadRecord, ...]) -> tuple[str, ...]:
        cmd = call.normalized
        targets = {
            identifier
            for fields in (cmd.path, cmd.query, cmd.body)
            if fields is not None
            for name in ("id", "ids")
            for identifier in self._identifiers(name, fields.get(name))
        }
        if not targets:
            return ()
        resource = CatalogEntry.resource(cmd.route_key.split(" ", 1)[1])
        sources = {
            key: source.id
            for key, entry in self._entries.items()
            if entry.effect == "read"
            and (source := entry.row_source) is not None
            and source.resource == resource
        }
        if not sources:
            return ()
        for read in reads:
            if read.route_key in sources:
                for _, record in self._records(read.data):
                    targets.discard(self._identifier(record.get(sources[read.route_key])))
        return tuple(sources) if targets else ()

    def with_snapshot(self, call: PreparedCall, reads: tuple[ReadRecord, ...]) -> PreparedCall:
        cmd = call.normalized
        resource = CatalogEntry.resource(cmd.route_key.split(" ", 1)[1])
        params = [(key, name, local) for key, name, _, local, _ in self._parameters(call)]
        targets = []
        related = {}
        primary = None
        for key, name, value in params:
            identifiers = self._identifiers(name, value)
            if not identifiers and not (name.endswith("Ids") and value == []):
                continue
            if name in ("id", "ids"):
                targets.extend(identifiers)
                if name == "id":
                    primary = identifiers[0]
            else:
                destination = self._entries[cmd.route_key].references[name]
                if destination is not None:
                    related[key] = (destination, name.removesuffix("s"), identifiers)
        # 无主编号的更新和整组授权可通过单条查询的参数定位。
        submitted = {name: value for _, name, value in params}
        single = (
            "id" not in submitted
            and "ids" not in submitted
            and (
                cmd.route_key.endswith("/update") or any(name.endswith("Ids") for name in submitted)
            )
        )
        if not targets and not related and not single:
            return call

        direct = {}
        paired = {}
        primary_record = None
        omitted = set()
        for read in reads:
            source = self._entries[read.route_key].row_source
            if source is None:
                continue
            origin = source.resource
            names = self._name_fields if source.name is None else (source.name,)
            for prefix, record in self._records(read.data):
                identifier = self._identifier(record.get(source.id))
                if identifier is not None:
                    direct[origin, identifier] = self._first_name(record, names)
                matches = primary is not None and identifier == primary
                if (
                    single
                    and origin == resource
                    and not prefix
                    and not isinstance(record.get("items"), list)
                ):
                    # 只认最近一条。同资源后续查询若查了不同对象，不回退到更早的结果。
                    primary_record = None
                    matches = all(
                        field in submitted
                        and field in record
                        and self._same_value(field.endswith("Id"), record[field], submitted[field])
                        for field in read.parameters
                    )
                if origin == resource and matches:
                    primary_record = record
                    omitted = {
                        path[len(prefix) :].split(".")[0].removesuffix("[]")
                        for path in read.omitted
                        if path.startswith(prefix)
                    }
                if origin == resource:
                    for _, field, _ in related.values():
                        ref = self._identifier(record.get(field))
                        if ref is not None:
                            paired[field, ref] = self._paired_name(record, field)

        def reference_name(destination, field, identifier):
            source = direct.get((destination, identifier))
            return source if source is not None else paired.get((field, identifier))

        current = {}
        current_names = {}
        removed = {}
        unchanged = []
        unread = []
        if primary_record is not None or (
            cmd.route_key.endswith("/update") and (primary is not None or single)
        ):
            for key, name, value in params:
                if (
                    primary_record is None
                    or name not in primary_record
                    or name in omitted
                    or not self._fully_read(primary_record[name], value)
                ):
                    # 调账写入的是增减量，没有可被覆盖的同名原值。
                    if name not in FieldValues.technical and name != "changePoint":
                        unread.append(key)
                    continue
                old = primary_record[name]
                if key in related and isinstance(old, list) and isinstance(value, list):
                    destination, field, identifiers = related[key]
                    new_ids = set(identifiers)
                    old_ids = self._identifiers(name, old)
                    removed[key] = {
                        item: reference_name(destination, field, item)
                        for item in old_ids
                        if item not in new_ids
                    }
                    current[key] = old_ids
                    if set(old_ids) == new_ids:
                        unchanged.append(key)
                    continue
                if self._same_value(name in ("id", "ids") or key in related, old, value):
                    unchanged.append(key)
                if isinstance(old, list) and name in FieldValues.technical:
                    continue
                current[key] = self._submitted_fields(old, value)
                if name.endswith("Id") and self._identifier(old) is not None:
                    destination = self._entries[cmd.route_key].references[name]
                    if destination is not None:
                        source = self._paired_name(primary_record, name)
                        if source is None:
                            source = reference_name(destination, name, str(old))
                        if source is not None:
                            current_names[key] = source[1]
        snapshot = PreviewSnapshot(
            names=tuple(direct.get((resource, identifier)) for identifier in targets),
            related={
                key: tuple(reference_name(destination, field, item) for item in identifiers)
                for key, (destination, field, identifiers) in related.items()
            },
            removed=removed,
            current=current,
            current_names=current_names,
            unread=tuple(unread),
            unchanged=tuple(unchanged),
        )
        return call.model_copy(update={"snapshot": snapshot})

    @cached_property
    def _entries(self) -> Mapping[str, CatalogEntry]:
        return self.resource.load()

    def caution(self, route_key: str) -> str | None:
        entry = self._entries.get(route_key)
        if entry is None or entry.effect != "write" or not entry.reason_zh:
            return None
        return (
            entry.reason_zh if FieldValues.language(self.translator) == "zh-CN" else entry.reason_en
        )

    def note(self, route_key: str, state: str) -> str | None:
        if state != "succeeded":
            return None
        # 历史提案对应的路由可能已下线。说明只取随包目录，绝不从接口返回体推断业务状态。
        entry = self._entries.get(route_key)
        if entry is None or entry.result_note is None:
            return None
        return entry.result_note[FieldValues.language(self.translator)]

    def _reference_text(
        self,
        display: FieldValues,
        snapshot: PreviewSnapshot,
        key: str,
        references: tuple[ActionTarget, ...],
    ) -> str:
        unnamed = display.catalog.translate("ai.preview.unnamed", display.locale)
        separator = "、" if display.locale == "zh-CN" else ", "

        def label(identifier: str, name: str | None) -> str:
            return name if name is not None else unnamed.format(id=identifier)

        if key not in snapshot.removed:
            if not references:
                return display.display("none")
            return separator.join(
                label(ref.id, ref.name) for ref in references[: self._target_limit]
            )

        old_ids = set(snapshot.current[key])
        added = [ref for ref in references if ref.id not in old_ids]
        removed = snapshot.removed[key]
        lines = []
        colon = "：" if display.locale == "zh-CN" else ": "
        if added:
            text = separator.join(label(ref.id, ref.name) for ref in added[: self._target_limit])
            lines.append(display.display("added") + colon + display.with_count(text, len(added)))
        if removed:
            text = separator.join(
                label(identifier, source[1] if source is not None else None)
                for identifier, source in removed.items()
            )
            lines.append(display.display("removed") + colon + text)
        kept = len(old_ids) - len(removed)
        if kept:
            lines.append(display.display("unchanged").format(count=kept))
        return "\n".join(lines) if lines else display.display("none")

    def _item_changes(
        self, display: FieldValues, current: list, items: list, prop: dict, definitions: dict
    ) -> str:
        previous = {str(item["id"]): item for item in current}
        separator = "：" if display.locale == "zh-CN" else ": "
        lines = []
        unchanged = 0
        for item in items:
            old = previous.pop(str(item["id"]), None)
            if old is None:
                name = display.display("added")
                text = display.structured(item, prop["items"], definitions, None, mode="added")
            else:
                changes = {
                    key: value
                    for key, value in item.items()
                    if key not in FieldValues.technical
                    and not self._same_value(key.endswith(("Id", "Ids")), old[key], value)
                }
                if not changes:
                    unchanged += 1
                    continue
                name = old["name"]
                text = display.structured(changes, prop["items"], definitions, old, mode="changes")
            lines.append(name + separator + text)
        for item in previous.values():
            lines.append(display.display("deleted") + separator + item["name"])
        if unchanged:
            lines.append(display.display("unchanged").format(count=unchanged))
        return "\n".join(lines)

    def proposal(self, row: AiActionDO, call: PreparedCall) -> Proposal:
        preview = []
        targets = []
        locale = FieldValues.language(self.translator)
        display = FieldValues(self.dates, self.translator, locale)
        definitions = call.spec.input_schema.get("$defs", {})
        for key, name, value, local, prop in self._parameters(call):
            if value is None and row.route_key.endswith("/create"):
                continue
            label = display.label(display.catalog, locale, name, prop)
            identifiers = self._identifiers(name, value)
            if name in ("id", "ids"):
                for identifier in identifiers:
                    source = call.snapshot.names[len(targets)]
                    targets.append(
                        ActionTarget(
                            label=label,
                            id=identifier,
                            name=source[1] if source is not None else None,
                        )
                    )
            unchanged = key in call.snapshot.unchanged
            current = call.snapshot.current.get(key)
            item_changes = self._item_list(current, local)
            references = ()
            if key in call.snapshot.related:
                references = tuple(
                    ActionTarget(
                        label=label, id=identifier, name=source[1] if source is not None else None
                    )
                    for identifier, source in zip(
                        identifiers, call.snapshot.related[key], strict=True
                    )
                )
                value_text = self._reference_text(display, call.snapshot, key, references)
            elif item_changes:
                value_text = self._item_changes(display, current, local, prop, definitions)
            elif value is None:
                value_text = display.display("unset" if unchanged else "clear")
            elif value == []:
                value_text = display.display("none")
            elif (
                isinstance(value, dict)
                or isinstance(value, list)
                and any(isinstance(item, dict) for item in value)
            ):
                value_text = display.structured(local, prop, definitions, current, mode="new")
            elif prop.get("format") == "date-time":
                value_text = local
            else:
                value_text = display.text(name, prop, local)
            if (
                isinstance(value, list)
                and len(value) > self._target_limit
                and key not in call.snapshot.removed
            ):
                if value_text is None:
                    value_text = json.dumps(local, ensure_ascii=False)
                value_text = display.with_count(value_text, len(value))
            current_text = None
            if key in call.snapshot.unread:
                current_text = display.display("unread")
            elif (
                not item_changes
                and key in call.snapshot.current
                and key not in call.snapshot.removed
            ):
                if current is None:
                    current_text = display.display("unset")
                elif isinstance(current, dict) or (
                    isinstance(current, list) and any(isinstance(x, dict) for x in current)
                ):
                    current_text = display.structured(
                        current, prop, definitions, current, mode="original"
                    )
                elif key in call.snapshot.current_names:
                    current_text = call.snapshot.current_names[key]
                    if not unchanged and current_text == value_text:
                        current_text += f" (#{current})"
                        value_text += f" (#{value})"
                else:
                    current_text = display.text(name, prop, current)
                    if current_text is None:
                        current_text = current if isinstance(current, str) else json.dumps(current)
                if unchanged and references:
                    current_text = value_text
            top = name == "parentId" and str(value) == "0"
            if top or (references and all(ref.name is not None for ref in references)):
                label = re.sub(r"(?<=\S)\s*(?:编号|IDs?)(?:\s*列表)?$", "", label)
            if top:
                value_text = display.display("top")
            if name == "parentId" and str(current) == "0":
                current_text = display.display("top")
            preview.append(
                PreviewField(
                    field=key,
                    technical=name in FieldValues.technical,
                    unchanged=unchanged,
                    references=references,
                    label=label,
                    value_text=value_text,
                    current_text=current_text,
                    value=json.dumps(
                        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                    ),
                )
            )
        entry = self._entries.get(row.route_key)
        return Proposal(
            id=row.id,
            route_key=row.route_key,
            summary=entry.name_en
            if locale == "en-US" and entry is not None and entry.name_en is not None
            else call.spec.summary,
            definition_hash=row.definition_hash,
            argument_hash=row.argument_hash,
            targets=tuple(targets),
            target_count=len(targets),
            preview=tuple(preview),
            caution=self.caution(row.route_key),
            expires_at=row.expires_at,
        )

    def receipt(self, row: AiActionDO, call: PreparedCall, now: datetime) -> Receipt:
        state, outcome, code = row.state, row.outcome, row.error_code
        if state == "pending" and now >= row.expires_at:
            state, outcome, code = "expired", "not_executed", Errors.ACTION_EXPIRED.code
        if state == "executing" and now >= row.execute_until:
            state, outcome, code = "unknown", "unknown", Errors.RESULT_UNKNOWN.code
        return Receipt(
            **self.proposal(row, call).model_dump(),
            state=state,
            outcome=outcome,
            error_code=code,
            error_text=self.errors.resolve(code),
            error_message=row.error_message,
            note=self.note(row.route_key, state),
            decision=row.decision,
            target_request_id=row.target_request_id,
        )

    _outcomes = {
        "succeeded": "成功",
        "failed": "失败",
        "rejected": "本人已拒绝，未执行",
        "expired": "已过期，未执行",
        "pending": "待本人确认，尚未执行",
        "executing": "执行中，尚无回执",
        "not_executed": "未执行",
        "rolled_back": "已回滚",
        "unknown": "结果待核实，不可重复执行",
    }

    @cached_property
    def _sensitive(self) -> frozenset[str]:
        # 写接口与查询接口的敏感字段可能分属不同条目。历史只复述不敏感的预览值。
        return frozenset(
            name.casefold() for entry in self._entries.values() for name in entry.sensitive_fields
        )

    def _sensitive_field(self, name: str) -> bool:
        return (
            name.casefold() in self._sensitive
            or re.search(r"password|credential|secret|token|api_?key|private_?key", name, re.I)
            is not None
        )

    def history(self, row: AiActionDO, now: datetime) -> str:
        call = self.decode(row)
        receipt = self.receipt(row, call, now)
        details = []
        remaining = 256
        for source in call.snapshot.names:
            if source is None or self._sensitive_field(source[0]):
                continue
            item = f"改动对象={source[1]}"
            if len(item) <= remaining:
                details.append(item)
                remaining -= len(item) + 1
        for field in receipt.preview:
            name = field.field.split(".")[1]
            if self._sensitive_field(name):
                continue
            if field.field in call.snapshot.related:
                sources = call.snapshot.related[field.field]
                if field.field in call.snapshot.removed:
                    sources += tuple(call.snapshot.removed[field.field].values())
                if any(
                    source is not None and self._sensitive_field(source[0]) for source in sources
                ):
                    continue
            # 仅向批准人展示嵌套内容，不将其中的自由文本或敏感字段写入模型历史。
            raw = json.loads(field.value)
            if (
                raw is None
                or isinstance(raw, dict)
                or isinstance(raw, list)
                and field.field not in call.snapshot.related
            ):
                continue
            value = field.value_text
            if value is None:
                value = raw if isinstance(raw, str) else field.value
            item = f"{field.label}={value}"
            if len(item) <= remaining:
                details.append(item)
                remaining -= len(item) + 1
        change = "：" + "，".join(details) if details else ""
        result = self._outcomes[receipt.state]
        if receipt.state == "failed" and receipt.error_message is not None:
            result += "，" + receipt.error_message
        record = f"【操作记录】{call.spec.summary}{change}。结果：{result}。"
        if receipt.note is not None:
            record += receipt.note
        return record
