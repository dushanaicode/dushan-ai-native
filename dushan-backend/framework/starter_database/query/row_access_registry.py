from types import MappingProxyType

from framework.starter_database.definitions.constants.row_access_error_codes import (
    RowAccessErrorCodes,
)
from framework.starter_database.query.row_access_target import RowAccessTarget


class RowAccessRegistry:
    """同一 Session 的行规则共享表集合，避免一层遗漏另一层的读取来源。"""

    def __init__(self, rules):
        self.rules = rules
        keys = set(rules[0].registry.entries)
        if any(set(rule.registry.entries) != keys for rule in rules):
            raise rules[0].failure(RowAccessErrorCodes.CONFIGURATION)
        entries = {}
        for key in sorted(keys):
            configs = [rule.registry.entries[key] for rule in rules]
            first = configs[0]
            if any(
                config.table is not first.table or config.model is not first.model
                for config in configs
            ):
                raise rules[0].failure(RowAccessErrorCodes.CONFIGURATION)
            entries[key] = RowAccessTarget(
                first.table,
                first.model,
                all(config.public for config in configs),
                tuple(sorted({name for config in configs for name in config.authority_columns})),
            )
        # 每个 metadata 只扫描一次，未登记子表指向受管父表的更新级联也必须拒绝。
        managed = {entry.table for entry in entries.values()}
        for metadata in {table.metadata for table in managed}:
            for table in metadata.tables.values():
                for constraint in table.foreign_key_constraints:
                    if (
                        constraint.onupdate is not None
                        and constraint.onupdate.upper() not in {"NO ACTION", "RESTRICT"}
                        and (table in managed or constraint.referred_table in managed)
                    ):
                        raise rules[0].failure(RowAccessErrorCodes.CONFIGURATION)
        self.entries = MappingProxyType(entries)

    def require(self, table):
        for rule in self.rules:
            rule.registry.require(table)
        return self.entries[table.key]

    def require_mapper(self, mapper):
        for rule in self.rules:
            rule.registry.require_mapper(mapper)
        return self.entries[mapper.local_table.key]

    def validate_statement(self, statement):
        tables = set()
        for rule in self.rules:
            tables.update(rule.registry.validate_statement(statement))
        return tables
