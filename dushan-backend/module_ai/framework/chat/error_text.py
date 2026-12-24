from framework.common.exception.registry.error_code_registry import ErrorCodeRegistry
from framework.starter_di.public import Inject, framework
from framework.starter_i18n.public import I18nTranslator
from module_ai.framework.tool.field_values import FieldValues


@framework()
class ErrorText:
    """只用登记的错误码和请求语言，不把异常正文或缺参模板发往界面。"""

    codes: ErrorCodeRegistry = Inject()
    translator: I18nTranslator = Inject()

    def resolve(self, code: int | None) -> str | None:
        if code is None:
            return None
        definition = self.codes.get_by_code(code)
        if definition is None:
            return None
        text = self.translator.catalog.resolve(
            definition.message_key, FieldValues.language(self.translator)
        )
        if text is None or "{" in text or "}" in text:
            return None
        return text
