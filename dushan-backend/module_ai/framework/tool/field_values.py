import json
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import JsonValue

from framework.common.dates.date_utils import DateUtils
from framework.starter_i18n.public import AcceptLanguageParser, I18nTranslator
from framework.starter_web.public import RequestContext
from module_ai.util.tool.argument_utils import ArgumentUtils


class FieldValues:
    """读结果和批准预览按同一份字段说明解释代码、时间与金额。"""

    def __init__(self, dates: DateUtils, translator: I18nTranslator, locale: str):
        self.dates = dates
        self.catalog = translator.catalog
        self.locale = locale

    @staticmethod
    def language(translator: I18nTranslator) -> str:
        return AcceptLanguageParser(translator.catalog.options).detect_lang(
            RequestContext.current().accept_language
        )

    _value_keys = {
        "TerminalEnum": "dict_label.terminal",
        "MemberPointBizTypeEnum": "dict_label.member_point_biz_type",
        "MemberExperienceBizTypeEnum": "dict_label.member_experience_biz_type",
        "BuiltinTypeEnum": "dict_label.common_builtin_type",
        "ProductStatusEnum": "ai.product_status",
        "StatusEnum": "dict_label.common_status",
        "CommonSexEnum": "dict_label.system_user_sex",
        "UserTypeEnum": "dict_label.user_type",
        "SocialTypeEnum": "dict_label.system_social_type",
        "ConfigModuleEnum": "dict_label.infra_config_module",
        "NotificationChannelEnum": "dict_label.system_notification_channel",
        "OAuth2GrantTypeEnum": "dict_label.system_oauth2_grant_type",
        "MemberTagActionEnum": "ai.tag_action",
        "NoticeTypeEnum": "dict_label.system_notice_type",
        "SmsTemplateTypeEnum": "dict_label.system_sms_template_type",
        "DataScope": "dict_label.system_data_scope",
        "SmsChannelEnum": "dict_label.system_sms_channel_code",
        "AnnouncementCategoryEnum": "dict_label.system_announcement_category",
        "AnnouncementStatusEnum": "dict_label.system_announcement_status",
        "AnnouncementVisibleScopeEnum": "dict_label.system_announcement_visible_scope",
        "JobStatusEnum": "dict_label.infra_job_status",
        "JobLogStatusEnum": "dict_label.infra_job_log_status",
        "MqLogStatusEnum": "dict_label.infra_mq_log_status",
        "FileStorageEnum": "dict_label.infra_file_storage",
        "DataSourceTypeEnum": "dict_label.infra_data_source_type",
        "MemberPointActionEnum": "dict_label.member_point_action",
        "MemberPointExpireTypeEnum": "dict_label.member_point_expire_type",
        "MemberProfileIndexCategoryEnum": "dict_label.member_profile_index_category",
        "MemberProfileIndexDataTypeEnum": "dict_label.member_profile_index_data_type",
    }

    @classmethod
    def value_key(cls, description: str | None) -> str | None:
        if not description:
            return None
        enum = re.search(r"\b(?:[A-Za-z][A-Za-z0-9]*Enum|DataScope)\b", description, re.ASCII)
        if enum is not None:
            return cls._value_keys.get(enum[0])
        if description == "处理状态（1-已处理，2-已忽略）":
            return "dict_label.infra_api_error_log_process_status"
        return None

    @classmethod
    def label(cls, catalog, locale: str, name: str, prop: dict) -> str:
        description = prop.get("description")
        if description and not description.isascii() and locale == "zh-CN":
            # 括号内保留单位，舍去枚举值清单，标签不带后续的填写说明。
            label = re.sub(r"[（(]\s*\d+\s*[-、:：][^）)]*[）)]", "", description)
            label = re.sub(r"([（(][^，,；;）)]*)[，,；;][^）)]*([）)])", r"\1\2", label)
            label = re.split(r"[，,；;]", label, 1)[0].strip()
            if name.endswith("Fen"):
                label = re.sub(r"[（(](?:单位[：:]?\s*)?分[）)]$", "", label)
            return label
        return catalog.translate(f"ai.preview.{name}", locale)

    def code(self, key: str, value: JsonValue) -> str | None:
        labels = []
        for item in value if isinstance(value, list) else [value]:
            if type(item) not in (str, int):
                return None
            text = self.catalog.resolve(f"{key}.{item}", self.locale)
            if text is None:
                return None
            labels.append(text)
        if not labels:
            return None
        return ("、" if self.locale == "zh-CN" else ", ").join(labels)

    @staticmethod
    def local_time(value: str, dates: DateUtils) -> str:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return dates.to_timezone(stamp).replace(tzinfo=None).isoformat(" ", timespec="seconds")

    @staticmethod
    def yuan(value: int, grouped: bool) -> str:
        units, cents = divmod(abs(value), 100)
        sign = "-" if value < 0 else ""
        whole = f"{units:,}" if grouped else str(units)
        return f"{sign}{whole}.{cents:02d}"

    def text(self, name: str, prop: dict, value: JsonValue) -> str | None:
        if isinstance(value, bool):
            return self.display("yes" if value else "no")
        if name.endswith("Fen") and type(value) is int:
            amount = self.yuan(value, True)
            return f"{amount} 元" if self.locale == "zh-CN" else f"CNY {amount}"
        if name == "status" and "description" not in prop and prop.get("maximum") == 1:
            return self.code("dict_label.common_status", value)
        if "enum" in prop and prop.get("type") == "string":
            return self.code(f"ai.option.{name}", value)
        key = self.value_key(prop.get("description"))
        if key is not None:
            return self.code(key, value)
        if isinstance(value, list) and all(type(item) in (str, int) for item in value):
            if not value:
                return self.display("none")
            return ("、" if self.locale == "zh-CN" else ", ").join(map(str, value))
        return None

    technical = frozenset(
        {
            "id",
            "ids",
            "requestId",
            "requestKey",
            "bizId",
            "version",
            "authorizationRevision",
            "credentialRevision",
            "expectedVersion",
            "leaseVersion",
            "orderVersion",
            "payVersion",
            "payRefundVersion",
            "refundVersion",
            "ruleVersion",
        }
    )

    def display(self, key: str) -> str:
        return self.catalog.translate(f"ai.display.{key}", self.locale)

    def with_count(self, text: str, count: int) -> str:
        if count <= 20:
            return text
        total = self.display("total").format(count=count)
        return f"{text}（{total}）" if self.locale == "zh-CN" else f"{text} ({total})"

    def structured(
        self,
        value,
        node: dict,
        definitions: dict,
        old,
        *,
        mode: Literal["original", "new", "added", "changes"],
    ) -> str:
        """有字段说明的对象按项列出，动态 JSON 和更深结构保留缩进。"""

        def pretty(item):
            return json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False)

        def render(item, schema, current, depth):
            schema = ArgumentUtils.branch(schema, item, definitions)
            if isinstance(item, list) and "items" in schema:
                parts = []
                for i, child in enumerate(item):
                    before = current[i] if isinstance(current, list) and i < len(current) else None
                    text = render(child, schema["items"], before, depth)
                    if depth == 0:
                        title = self.display("item").format(index=i + 1)
                        text = title + ("：" if self.locale == "zh-CN" else ": ") + text
                    parts.append(text)
                return "\n".join(parts)
            if not isinstance(item, dict) or "properties" not in schema or depth > 1:
                return pretty(item)
            props = schema["properties"]
            labels = []
            for name, raw in item.items():
                if name in self.technical or name not in props:
                    continue
                prop = props[name]
                label = self.label(self.catalog, self.locale, name, prop)
                before = current.get(name) if isinstance(current, dict) else None
                text = field_text(name, raw, prop, current, before, depth, mode == "original")
                if mode == "changes" and depth == 0:
                    previous = field_text(name, before, prop, current, before, depth, True)
                    text = f"{previous} → {text}"
                labels.append(f"{label} {text}")
            return ("；" if self.locale == "zh-CN" else "; ").join(labels)

        def field_text(name, raw, prop, current, before, depth, original):
            if raw is None:
                return self.display("unset" if original or before is None else "clear")
            if isinstance(raw, (dict, list)):
                return render(raw, prop, before, depth + 1)
            if (
                name.endswith("Id")
                and isinstance(current, dict)
                and str(before) == str(raw)
                and isinstance(current.get(name[:-2] + "Name"), str)
            ):
                return current[name[:-2] + "Name"]
            if raw == "":
                return self.display("empty")
            text = self.text(name, prop, raw)
            return str(raw) if text is None else text

        if (
            mode in ("new", "original")
            and isinstance(value, dict)
            and any(isinstance(v, (dict, list)) for v in value.values())
        ):
            return pretty(value)
        return render(value, node, old, 0)
