from sqlalchemy import BINARY, ColumnElement, cast, type_coerce
from sqlalchemy.orm import InstrumentedAttribute

from framework.starter_i18n.public import I18nTranslator


def matching_presets(
    translator: I18nTranslator, language: str | None, prefix: str, keyword: str
) -> list[tuple[str, str]]:
    """从已加载的词条返回译名命中的稳定标识与中文原名，供查询在分页前成对过滤。"""
    catalog = translator.catalog
    if not catalog.options.enabled or "zh-CN" not in catalog.bundles:
        return []
    needle = keyword.casefold()
    matches = []
    for resource in catalog.bundles["zh-CN"].values():
        for key, original in resource.items():
            if not key.startswith(prefix):
                continue
            display = translator.translate_any_scope(key, language, default=original)
            if display != original and needle in display.casefold():
                matches.append((key.removeprefix(prefix), original))
    return matches


def exact_text(column: InstrumentedAttribute) -> ColumnElement[str]:
    """与展示时的字符串判定一致。MySQL 系按字节比对，绑定参数仍为文本。"""
    sql_type = column.type.with_variant(BINARY(), "mysql", "tidb", "oceanbase")
    return type_coerce(cast(column, sql_type), column.type)
