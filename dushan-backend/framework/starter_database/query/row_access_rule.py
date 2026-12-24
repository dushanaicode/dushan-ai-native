from abc import ABC, abstractmethod

from framework.common.exception.core.error_code import ErrorCode
from framework.starter_database.definitions.constants.row_access_error_codes import (
    RowAccessErrorCodes,
)
from framework.starter_database.query.row_access_policy import RowAccessPolicy
from framework.starter_database.spi.session_policy import SessionPolicy


class RowAccessRule(SessionPolicy, ABC):
    """组件提供约束，Database 只安装一次 SQL/flush 处理和写入预检查。"""

    def bind(self, session):
        rules = tuple(rule for rule in session.access_policies if isinstance(rule, RowAccessRule))
        if rules[0] is self:
            session._row_access_policy = RowAccessPolicy(rules)
            session._row_access_policy.bind(session)

    def check(self, session):
        if session._row_access_policy.rules[0] is self:
            session._row_access_policy.check(session)

    @abstractmethod
    def scope_key(self): ...

    def requires_scope(self, config) -> bool:
        """默认仅非公开表需要绑定会话作用域；规则可对公开表追加绑定条件。"""
        return not config.public

    def public_scope_key(self):
        """公开表跨界复用检查标记；默认不区分额外执行边界。"""
        return None

    @abstractmethod
    def authorize_action(self, config, operation) -> None: ...

    @abstractmethod
    def condition(self, config, operation, *, orm=False, entity=None): ...

    @abstractmethod
    def validate_row(self, config, row, operation): ...

    def validate_change(self, config, row, changed):
        """默认禁止修改本规则声明的归属列；允许受控变更的规则显式覆盖。"""
        if set(changed) & set(config.authority_columns):
            raise self.failure(RowAccessErrorCodes.WRITE)

    @abstractmethod
    def failure(self, reason: "ErrorCode"): ...
