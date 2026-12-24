from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import (
    Column,
    Delete,
    Insert,
    Table,
    UniqueConstraint,
    Update,
    and_,
    bindparam,
    event,
    inspect,
    or_,
    select,
    true,
    tuple_,
)
from sqlalchemy.engine import CursorResult
from sqlalchemy.sql import operators, visitors
from sqlalchemy.sql.elements import (
    BinaryExpression,
    BindParameter,
    BooleanClauseList,
    ClauseElement,
    ClauseList,
    Grouping,
    Tuple,
)
from sqlalchemy.util import immutabledict

from framework.starter_database.definitions.constants.row_access_error_codes import (
    RowAccessErrorCodes,
)
from framework.starter_database.model.model_policy import ModelPolicy
from framework.starter_database.query.combined_condition_builder import CombinedConditionBuilder
from framework.starter_database.query.dml_read_sources import DmlReadSources
from framework.starter_database.query.row_access_registry import RowAccessRegistry
from framework.starter_database.repository.atomic_upsert import AtomicUpsert
from framework.starter_database.session.write_result import WriteResult
from framework.starter_database.spi.session_policy import SessionPolicy

# 单批主键绑定上限，确保在 DM/Oracle(1000)、SQLite/PostgreSQL(32766) 与 MySQL(65535) 下均不超限。
_TARGET_BATCH_SIZE = 500


class RowAccessPolicy(SessionPolicy):
    """同一 Session 的行级策略先组合，再统一校验表动作、SQL 与写入结果。"""

    def __init__(self, rules):
        self.rules = rules
        self.registry = RowAccessRegistry(rules)
        self.builder = CombinedConditionBuilder(self.registry, rules)
        self._internal = ContextVar(f"row_access_preflight_{id(self)}", default=False)

    def failure(self, reason):
        return self.rules[0].failure(reason)

    def check(self, session):
        for rule, previous in session._row_access_keys.items():
            if previous != rule.scope_key():
                raise rule.failure(RowAccessErrorCodes.STALE)
        for rule, previous in session._row_access_public_keys.items():
            if previous != rule.public_scope_key():
                raise rule.failure(RowAccessErrorCodes.STALE)

    def _bind_scope(self, session, configs):
        for rule in self.rules:
            rule_configs = [rule.registry.require(config.table) for config in configs]
            if any(rule.requires_scope(config) for config in rule_configs):
                if rule not in session._row_access_keys:
                    session._row_access_keys[rule] = rule.scope_key()
            if any(config.public for config in rule_configs):
                if rule not in session._row_access_public_keys:
                    session._row_access_public_keys[rule] = rule.public_scope_key()
        self.check(session)

    def _authorize_action(self, config, operation):
        for rule in self.rules:
            rule.authorize_action(rule.registry.require(config.table), operation)

    def _validate_row(self, config, row, operation):
        for rule in self.rules:
            rule.validate_row(rule.registry.require(config.table), row, operation)

    def _validate_change(self, config, row, changed):
        for rule in self.rules:
            rule.validate_change(rule.registry.require(config.table), row, changed)

    def bind(self, session):
        session._row_access_keys = {}
        session._row_access_public_keys = {}
        event.listen(session, "do_orm_execute", self.before_execute, retval=True)
        event.listen(session, "before_flush", self.before_flush)
        event.listen(session, "after_attach", self.after_attach)

    def after_attach(self, session, instance):
        config = self.registry.require_mapper(inspect(instance).mapper)
        self._bind_scope(session, (config,))

    @contextmanager
    def _preflight(self, session):
        token = self._internal.set(True)
        try:
            with session.no_autoflush:
                yield
        finally:
            self._internal.reset(token)

    @staticmethod
    def _update_columns(statement, parameters):
        columns = set()
        if statement._values is not None:
            columns.update(key if isinstance(key, str) else key.key for key in statement._values)
        if statement._ordered_values is not None:
            columns.update(
                key if isinstance(key, str) else key.key for key, _ in statement._ordered_values
            )
        if parameters is not None:
            rows = parameters if isinstance(parameters, (list, tuple)) else (parameters,)
            for row in rows:
                columns.update(row)
        return columns

    @staticmethod
    def _batch_size(config) -> int:
        width = max(1, len(config.table.primary_key.columns))
        return max(1, _TARGET_BATCH_SIZE // width)

    @staticmethod
    def _target_predicate(config, identifiers):
        return tuple_(*config.table.primary_key).in_(
            bindparam(
                "_dushan_dp_targets",
                [tuple(row) for row in identifiers],
                expanding=True,
                unique=True,
            )
        )

    @staticmethod
    def _lock_target_ids(session, config, statement, parameters, *, condition) -> list[tuple]:
        criteria = (
            statement._where_criteria
            if condition is None
            else (*statement._where_criteria, condition)
        )
        business = and_(true(), *criteria)
        rows = session.execute(
            select(*config.table.primary_key).where(business).with_for_update(),
            parameters,
        ).all()
        return list(dict.fromkeys(tuple(row) for row in rows))

    @classmethod
    def _is_bound_value(cls, expression) -> bool:
        if isinstance(expression, BindParameter):
            return True
        if isinstance(expression, Grouping):
            return cls._is_bound_value(expression.element)
        if isinstance(expression, ClauseList):
            return bool(expression.clauses) and all(
                cls._is_bound_value(item) for item in expression.clauses
            )
        return False

    @classmethod
    def _column_in_pk(cls, expression, pk_columns: frozenset) -> frozenset:
        if isinstance(expression, Grouping):
            expression = expression.element
        if isinstance(expression, Column):
            col = expression._deannotate()
            return frozenset({col}) if col in pk_columns else frozenset()
        if isinstance(expression, Tuple):
            return frozenset(
                item._deannotate()
                for item in expression.clauses
                if isinstance(item, Column) and item._deannotate() in pk_columns
            )
        return frozenset()

    @classmethod
    def _explicit_pk_columns(cls, node, pk_columns: frozenset) -> frozenset:
        if isinstance(node, Grouping):
            return cls._explicit_pk_columns(node.element, pk_columns)
        if isinstance(node, BooleanClauseList):
            if node.operator is operators.and_:
                matched = set()
                for clause in node.clauses:
                    matched.update(cls._explicit_pk_columns(clause, pk_columns))
                return frozenset(matched)
            if node.operator is operators.or_:
                if not node.clauses:
                    return frozenset()
                sets = [cls._explicit_pk_columns(clause, pk_columns) for clause in node.clauses]
                return frozenset.intersection(*sets)
        if isinstance(node, BinaryExpression):
            if node.operator is operators.eq:
                if cls._is_bound_value(node.right):
                    return cls._column_in_pk(node.left, pk_columns)
                if cls._is_bound_value(node.left):
                    return cls._column_in_pk(node.right, pk_columns)
            if node.operator is operators.in_op and cls._is_bound_value(node.right):
                return cls._column_in_pk(node.left, pk_columns)
        return frozenset()

    @classmethod
    def _has_explicit_pk_target(cls, config, statement) -> bool:
        """判断 WHERE 顶层是否以绑定值显式指定完整主键目标（而非一般业务过滤或子查询）。"""
        pk_columns = frozenset(column._deannotate() for column in config.table.primary_key.columns)
        if not pk_columns:
            return False
        matched = set()
        for criterion in statement._where_criteria:
            matched.update(cls._explicit_pk_columns(criterion, pk_columns))
        return pk_columns <= matched

    def _execute_targeted(self, state, config, statement, identifiers, *, condition):
        """在同一事务内分块完成级联预检与受控 DML，避免无界主键参数展开。"""
        if not identifiers:
            state.statement = statement.where(self._target_predicate(config, ()))
            token = self._internal.set(True)
            try:
                return state.invoke_statement()
            finally:
                self._internal.reset(token)
        batch_size = self._batch_size(config)
        chunks = [
            identifiers[start : start + batch_size]
            for start in range(0, len(identifiers), batch_size)
        ]
        if isinstance(statement, Delete) and self._has_delete_cascades(config):
            for chunk in chunks:
                self._cascades(state.session, config, self._target_predicate(config, chunk))
        if len(chunks) == 1:
            target = self._target_predicate(config, chunks[0])
            state.statement = (
                statement.where(target) if condition is None else statement.where(target, condition)
            )
            # ORM synchronize_session 的内部 SELECT 使用已经过滤并锁定的目标集合；
            # 它不是新的业务读取，不额外要求工作负载拥有 select 权限。
            token = self._internal.set(True)
            try:
                return state.invoke_statement()
            finally:
                self._internal.reset(token)
        returns_rows = bool(statement._returning)
        all_rows = []
        metadata = None
        total_rowcount = 0
        unknown_rowcount = False
        token = self._internal.set(True)
        try:
            for chunk in chunks:
                target = self._target_predicate(config, chunk)
                chunk_statement = (
                    statement.where(target)
                    if condition is None
                    else statement.where(target, condition)
                )
                result = state.invoke_statement(chunk_statement)
                try:
                    metadata = result._metadata
                    if returns_rows:
                        all_rows.extend(result.fetchall())
                    if isinstance(result, CursorResult) and result.rowcount >= 0:
                        total_rowcount += result.rowcount
                    else:
                        unknown_rowcount = True
                finally:
                    result.close()
        finally:
            self._internal.reset(token)
        if unknown_rowcount:
            rowcount = len(all_rows) if returns_rows else -1
        else:
            rowcount = total_rowcount
        return WriteResult(
            metadata,
            all_rows,
            rowcount=rowcount,
            primary_keys=[],
            returns_rows=returns_rows,
        )

    def before_execute(self, state):
        if self._internal.get():
            return None
        statement = state.statement
        self._validate_parameters(statement, state.parameters)

        def bind_scope(tables):
            self._bind_scope(state.session, [self.registry.require(table) for table in tables])

        if state.is_select:
            state.statement = self.builder.select(statement, bind_scope=bind_scope)
            if state.is_column_load and state.bind_mapper is not None:
                config = self.registry.require_mapper(state.bind_mapper)
                state.statement = state.statement.where(self.builder.condition(config, "select"))
            return None
        bind_scope(self.registry.validate_statement(statement))
        if not isinstance(statement, (Insert, Update, Delete)) or not isinstance(
            statement.table, Table
        ):
            raise self.failure(RowAccessErrorCodes.CONFIGURATION)
        if (
            isinstance(statement, (Update, Delete))
            and state.session.autoflush
            and state.execution_options.get("autoflush", True)
        ):
            state.session.flush()
        statement = self._subqueries(statement)
        if isinstance(statement, (Update, Delete)):
            # 子查询内部由 builder 处理；裸 FROM/USING 表同样受读取范围约束。
            statement = DmlReadSources.filter(statement, self.registry, self.builder)
        if isinstance(statement, (Insert, Update)) and statement._values is not None:
            statement._values = immutabledict(statement._values)
        state.statement = statement
        config = self.registry.require(statement.table)
        if isinstance(statement, Insert):
            self._authorize_action(config, "insert")
            if isinstance(statement, AtomicUpsert):
                self._authorize_action(config, "update")
                return self._insert(state, config)
            ModelPolicy.validate_insert_statement(statement)
        elif isinstance(statement, Update):
            self._authorize_action(config, "update")
            forbidden = {
                *config.authority_columns,
                *(column.key for column in config.table.primary_key),
            }
            if self._update_columns(statement, state.parameters) & forbidden:
                raise self.failure(RowAccessErrorCodes.WRITE)
        else:
            self._authorize_action(config, "delete")
        if config.public:
            if isinstance(statement, Delete) and self._has_delete_cascades(config):
                with self._preflight(state.session):
                    identifiers = self._lock_target_ids(
                        state.session, config, statement, state.parameters, condition=None
                    )
                return self._execute_targeted(state, config, statement, identifiers, condition=None)
            return None
        if isinstance(statement, Insert):
            return self._insert(state, config)

        operation = "update" if isinstance(statement, Update) else "delete"
        condition = self.builder.condition(config, operation)
        explicit_target = self._has_explicit_pk_target(config, statement)
        with self._preflight(state.session):
            identifiers = self._lock_target_ids(
                state.session, config, statement, state.parameters, condition=condition
            )
            if explicit_target:
                business = and_(true(), *statement._where_criteria)
                denied = (
                    select(1)
                    .select_from(config.table)
                    .where(business, condition.is_not(true()))
                    .limit(1)
                    .with_for_update()
                )
                if state.session.scalar(denied, state.parameters) is not None:
                    raise self.failure(RowAccessErrorCodes.WRITE)
        return self._execute_targeted(state, config, statement, identifiers, condition=condition)

    def _validate_parameters(self, statement, parameters):
        if parameters is None:
            return
        declared = {
            node.key
            for node in visitors.iterate(statement)
            if isinstance(node, BindParameter) and not node.unique
        }
        if any(name.startswith("_dushan_dp_") for name in declared):
            raise self.failure(RowAccessErrorCodes.CONFIGURATION)
        if isinstance(statement, (Insert, Update)):
            declared.update(statement.table.c.keys())
        rows = parameters if isinstance(parameters, (list, tuple)) else (parameters,)
        if any(set(row) - declared for row in rows):
            raise self.failure(RowAccessErrorCodes.CONFIGURATION)

    def _subqueries(self, expression):
        return self.builder.expression(expression)

    def _cascades(self, session, parent, targets, visited=frozenset()):
        """数据库 FK 级联也必须逐层授权，不能由合法父记录删除隐藏子记录。"""
        if parent.table.key in visited:
            raise self.failure(RowAccessErrorCodes.CONFIGURATION)
        for table in parent.table.metadata.tables.values():
            for constraint in table.foreign_key_constraints:
                action = (constraint.ondelete or "").upper()
                if (
                    action not in {"CASCADE", "SET NULL", "SET DEFAULT"}
                    or constraint.referred_table is not parent.table
                ):
                    continue
                child = self.registry.require(table)
                self._bind_scope(session, (child,))
                elements = tuple(constraint.elements)
                condition = tuple_(*(item.parent for item in elements)).in_(
                    select(*(item.column for item in elements)).where(targets)
                )
                operation = "delete" if action == "CASCADE" else "update"
                permission = self.builder.condition(child, operation)
                if operation == "update" and set(constraint.column_keys) & set(
                    child.authority_columns
                ):
                    permission = ~true()
                with self._preflight(session):
                    affected = session.execute(
                        select(*table.primary_key).where(condition).with_for_update()
                    ).all()
                    if (
                        session.scalar(
                            select(1)
                            .select_from(table)
                            .where(condition, permission.is_not(true()))
                            .limit(1)
                            .with_for_update()
                        )
                        is not None
                    ):
                        raise self.failure(RowAccessErrorCodes.WRITE)
                if affected and action == "CASCADE":
                    self._cascades(session, child, condition, visited | {parent.table.key})

    def _insert(self, state, config):
        statement = state.statement
        rows = ModelPolicy._insert_rows(statement, state.parameters)
        if not rows:
            raise self.failure(RowAccessErrorCodes.WRITE)
        for row in rows:
            self._validate_row(config, row, "insert")
        statement = statement._generate()
        statement._values, statement._multi_values = None, ()
        state.statement = statement
        state.parameters = rows[0] if len(rows) == 1 else rows
        if not isinstance(statement, AtomicUpsert):
            return None
        forbidden_updates = {
            *config.authority_columns,
            *(column.key for column in config.table.primary_key),
        }
        if len(rows) != 1 or set(statement.update_columns) & forbidden_updates:
            raise self.failure(RowAccessErrorCodes.WRITE)
        row = rows[0]
        self._check_conflicts(state.session, config, row)
        secured = statement._generate()
        secured.access_condition = and_(
            statement.access_condition if statement.access_condition is not None else true(),
            self.builder.condition(config, "update"),
        )
        state.statement = secured
        result = state.invoke_statement()
        # 方言可能把冲突更新变成 no-op，必须明确验证目标而不是声称成功。
        matches = and_(*(config.table.c[name] == row[name] for name in statement.conflict_columns))
        with self._preflight(state.session):
            target = state.session.scalar(
                select(1)
                .select_from(config.table)
                .where(matches, secured.access_condition)
                .with_for_update()
            )
        if target is None:
            raise self.failure(RowAccessErrorCodes.WRITE)
        return result

    def _check_conflicts(self, session, config, row):
        table = config.table
        keys = [tuple(table.primary_key.columns)]
        keys.extend(
            tuple(item.columns) for item in table.constraints if isinstance(item, UniqueConstraint)
        )
        keys.extend(tuple(item.columns) for item in table.indexes if item.unique)
        conditions = []
        for key in keys:
            if all(column.key in row and row[column.key] is not None for column in key):
                conditions.append(and_(*(column == row[column.key] for column in key)))
        if not conditions:
            raise self.failure(RowAccessErrorCodes.CONFIGURATION)
        conflict = or_(*conditions)
        allowed = self.builder.condition(config, "update")
        with self._preflight(session):
            if (
                session.scalar(
                    select(1)
                    .select_from(table)
                    .where(conflict, allowed.is_not(true()))
                    .limit(1)
                    .with_for_update()
                )
                is not None
            ):
                raise self.failure(RowAccessErrorCodes.WRITE)
            session.execute(select(*table.primary_key).where(conflict).with_for_update()).all()

    @staticmethod
    def _has_delete_cascades(parent):
        return any(
            constraint.ondelete is not None
            and constraint.ondelete.upper() in {"CASCADE", "SET NULL", "SET DEFAULT"}
            and constraint.referred_table is parent.table
            for table in parent.table.metadata.tables.values()
            for constraint in table.foreign_key_constraints
        )

    def before_flush(self, session, flush_context, instances):
        existing = defaultdict(list)
        public_deletes = defaultdict(list)
        for operation, objects in (
            ("insert", session.new),
            ("update", session.dirty),
            ("delete", session.deleted),
        ):
            for obj in objects:
                if operation == "update" and not session.is_modified(
                    obj, include_collections=False
                ):
                    continue
                state = inspect(obj)
                config = self.registry.require_mapper(state.mapper)
                self._bind_scope(session, (config,))
                attributes = {
                    column.key: state.mapper.get_property_by_column(column).key
                    for column in config.table.columns
                }
                for attribute in attributes.values():
                    value = state.dict.get(attribute)
                    if isinstance(value, ClauseElement):
                        extra = self.registry.validate_statement(value)
                        if extra:
                            self._bind_scope(
                                session, [self.registry.require(table) for table in extra]
                            )
                        setattr(obj, attribute, self._subqueries(value))
                self._authorize_action(config, operation)
                if operation != "insert":
                    primary_keys = tuple(column.key for column in config.table.primary_key)
                    if any(
                        state.attrs[attributes[name]].history.has_changes() for name in primary_keys
                    ):
                        raise self.failure(RowAccessErrorCodes.WRITE)
                if config.public:
                    if operation == "delete":
                        public_deletes[config.table.key].append(state.identity)
                    continue
                if operation == "insert":
                    row = {
                        column: state.dict[attr]
                        for column, attr in attributes.items()
                        if attr in state.dict
                    }
                    self._validate_row(config, row, operation)
                    continue
                changed = frozenset(
                    name
                    for name in config.authority_columns
                    if state.attrs[attributes[name]].history.has_changes()
                )
                if changed:
                    if operation != "update":
                        raise self.failure(RowAccessErrorCodes.WRITE)
                    row = {
                        name: state.dict[attributes[name]]
                        for name in config.authority_columns
                        if attributes[name] in state.dict
                    }
                    self._validate_change(config, row, changed)
                existing[(config.table.key, operation)].append(state.identity)
        for (key, operation), identifiers in existing.items():
            config = self.registry.entries[key]
            primary_keys = tuple(config.table.primary_key.columns)
            unique_identifiers = list(dict.fromkeys(identifiers))
            batch_size = self._batch_size(config)
            for start in range(0, len(unique_identifiers), batch_size):
                chunk = unique_identifiers[start : start + batch_size]
                target = tuple_(*primary_keys).in_(chunk)
                with self._preflight(session):
                    result = session.execute(
                        select(*primary_keys)
                        .where(target, self.builder.condition(config, operation))
                        .with_for_update()
                    ).all()
                if len(result) != len(chunk):
                    raise self.failure(RowAccessErrorCodes.WRITE)
                if operation == "delete" and self._has_delete_cascades(config):
                    self._cascades(session, config, target)
        for key, identifiers in public_deletes.items():
            config = self.registry.entries[key]
            if not self._has_delete_cascades(config):
                continue
            primary_keys = tuple(config.table.primary_key.columns)
            unique_identifiers = list(dict.fromkeys(identifiers))
            batch_size = self._batch_size(config)
            for start in range(0, len(unique_identifiers), batch_size):
                chunk = unique_identifiers[start : start + batch_size]
                target = tuple_(*primary_keys).in_(chunk)
                with self._preflight(session):
                    session.execute(select(*primary_keys).where(target).with_for_update()).all()
                self._cascades(session, config, target)
