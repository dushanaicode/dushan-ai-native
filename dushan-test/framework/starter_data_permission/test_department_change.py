from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import Integer, MetaData, String, insert, literal, select, update
from sqlalchemy.orm import mapped_column

from fixtures.database_fixtures import owned_table_set
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.decorators.data_permission import data_permission
from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
    DataPermissionErrorCodes,
)
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_data_permission.model.data_permission_model import DataPermissionModel
from framework.starter_database.model.base_do import BaseDO

from .test_writes import row


class _ApproveAllExemptions:
    async def workload_actions(self, identity, capability):
        return {}

    async def workload_resources(self, identity, capability):
        return {}

    async def authorize(self, identity, resource, operation, reason):
        return reason == "dept-reassignment-test"


async def test_all_scope_can_reassign_and_clear_department(permission_case):
    case = permission_case
    await case.set_rules(DataScope.ALL)
    async with case.enter():
        async with case.database.transaction() as session:
            item = await session.get(case.Item, 1)
            item.dept_id = "d999"
            await session.flush()
        async with case.database.read_session() as session:
            assert (
                await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) == "d999"
            )
        async with case.database.transaction() as session:
            item = await session.get(case.Item, 1)
            item.dept_id = None
            await session.flush()
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) is None


async def test_exempt_operator_can_reassign_and_clear_department(permission_case):
    case = permission_case
    case.service.exemptions = _ApproveAllExemptions()
    async with case.enter():
        async with case.service.exempt(
            case.Item.__tablename__, "update", reason="dept-reassignment-test"
        ):
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = "d999"
                await session.flush()
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = None
                await session.flush()
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) is None


async def test_department_scope_allows_in_scope_and_rejects_out_of_scope_with_rollback(
    permission_case,
):
    case = permission_case
    await case.set_rules(DataScope.DEPT_CUSTOM, custom=("d1", "d2"))
    async with case.enter():
        async with case.database.transaction() as session:
            item = await session.get(case.Item, 1)
            item.dept_id = "d2"
            await session.flush()
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) == "d2"
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.value = 99
                item.dept_id = "d3"
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.read_session() as session:
            item = await session.get(case.Item, 1)
            assert item.dept_id == "d2"
            assert item.value == 1


async def test_self_scope_member_match_cannot_reassign_department(permission_case):
    case = permission_case
    async with case.enter():
        async with case.database.transaction() as session:
            item = await session.get(case.Item, 1)
            item.value = 20
            await session.flush()
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = "d2"
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.transaction() as session:
            session.add(case.Item(**{**row(10), "dept_id": None}))
            await session.flush()
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 10)
                item.dept_id = "d1"
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) == "d1"
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 10)) is None


@pytest.mark.parametrize(
    ("scope", "custom"),
    [
        (DataScope.SELF, ()),
        (DataScope.DEPT_ONLY, ()),
        (DataScope.DEPT_AND_CHILD, ()),
        (DataScope.DEPT_CUSTOM, ("d1", "d2")),
    ],
)
async def test_non_all_scope_cannot_clear_department(permission_case, scope, custom):
    case = permission_case
    await case.set_rules(scope, custom=custom)
    async with case.enter():
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = None
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) == "d1"


async def test_other_ownership_columns_and_core_update_remain_rejected(permission_case):
    case = permission_case
    await case.set_rules(DataScope.ALL)
    async with case.enter():
        for changes in (
            {"user_id": "m3"},
            {"id": 99},
            {"dept_id": "d2", "user_id": "m3"},
        ):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    item = await session.get(case.Item, 1)
                    for field, value in changes.items():
                        setattr(item, field, value)
                    await session.flush()
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        for new_dept in ("d2", None):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(
                        update(case.Item).where(case.Item.id == 1).values(dept_id=new_dept)
                    )
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.read_session() as session:
            item = await session.get(case.Item, 1)
            assert (item.id, item.user_id, item.dept_id) == (1, "m1", "d1")


async def test_missing_or_invalid_new_department_value_rejected(permission_case):
    case = permission_case
    await case.set_rules(DataScope.ALL)
    async with case.enter():
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = 123
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                item.dept_id = literal("d2")
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                session.expire(item, ["user_id"])
                item.dept_id = "d2"
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                item = await session.get(case.Item, 1)
                del item.dept_id
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.read_session() as session:
            assert await session.scalar(select(case.Item.dept_id).where(case.Item.id == 1)) == "d1"


async def test_integer_department_scope_values_conversion(permission_case, monkeypatch):
    case = permission_case
    suffix = uuid4().hex[:12]
    metadata = MetaData()
    UserRecord = type(
        "UserRecord_" + suffix,
        (BaseDO,),
        {
            "__tablename__": "dp_user_record_" + suffix,
            "metadata": metadata,
            "dept_id": mapped_column(Integer, nullable=True),
            "name": mapped_column(String(64), nullable=False),
        },
    )
    UserRecord = data_permission(
        permission_type="both", user_id_column="id", dept_id_column="dept_id"
    )(UserRecord)

    async with owned_table_set(case.schema, metadata.sorted_tables):
        async with case.schema.begin() as connection:
            now = datetime.now(UTC).replace(tzinfo=None)
            await connection.execute(
                insert(UserRecord.__table__),
                [dict(id=10, dept_id=100, name="alice", create_time=now, update_time=now)],
            )

        dp_registry = DataPermissionRegistry(
            [
                UserRecord,
                DataPermissionModel(case.rules, True),
                DataPermissionModel(case.members, True),
                DataPermissionModel(case.provider.revisions, True),
            ]
        )
        dp_policy = DataPermissionPolicy(dp_registry, case.service)

        monkeypatch.setattr(case.database._transactions.policy, "session_policies", [])
        await case.set_rules(DataScope.DEPT_CUSTOM, member="10", custom=("100", "200"))
        with case.database.use_session_policy(dp_policy):
            async with case.enter(case.issue(member="10", department="100")[0]):
                async with case.database.transaction() as session:
                    record = await session.get(UserRecord, 10)
                    record.dept_id = 200
                    await session.flush()
                async with case.database.read_session() as session:
                    assert (await session.get(UserRecord, 10)).dept_id == 200

                with pytest.raises(DataPermissionException) as caught:
                    async with case.database.transaction() as session:
                        record = await session.get(UserRecord, 10)
                        record.dept_id = 300
                        await session.flush()
                assert caught.value.error_code is DataPermissionErrorCodes.WRITE

                with pytest.raises(DataPermissionException) as caught:
                    async with case.database.transaction() as session:
                        record = await session.get(UserRecord, 10)
                        record.dept_id = None
                        await session.flush()
                assert caught.value.error_code is DataPermissionErrorCodes.WRITE

                with pytest.raises(DataPermissionException) as pk_caught:
                    async with case.database.transaction() as session:
                        record = await session.get(UserRecord, 10)
                        record.id = 99
                        await session.flush()
                assert pk_caught.value.error_code is DataPermissionErrorCodes.WRITE

        await case.set_rules(DataScope.ALL, member="10")
        with case.database.use_session_policy(dp_policy):
            async with case.enter(case.issue(member="10", department="100")[0]):
                async with case.database.transaction() as session:
                    record = await session.get(UserRecord, 10)
                    record.dept_id = None
                    await session.flush()
                async with case.database.read_session() as session:
                    assert (await session.get(UserRecord, 10)).dept_id is None
