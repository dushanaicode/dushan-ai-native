"""在会员应用的原始 MySQL 连接池上核对积分、经验和等级。"""

import asyncio
from contextlib import asynccontextmanager
from contextvars import Context
from itertools import accumulate

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from framework.common.enums import StatusEnum
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import MemberPointBizTypeEnum
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service import MemberPointAccountService

pytestmark = pytest.mark.asyncio(loop_scope="module")
_ORDER_GIVE = MemberPointBizTypeEnum.ORDER_GIVE.code
_ORDER_USE = MemberPointBizTypeEnum.ORDER_USE.code


@asynccontextmanager
async def _transaction(app):
    application = app.state.application_context
    database = app.state.database
    with application.execution(), database.scope():
        async with database.transaction() as session:
            yield application.container, session


@pytest_asyncio.fixture(loop_scope="module")
async def user_id(member_app):
    async with asyncio.timeout(15), _transaction(member_app) as (_, session):
        user = MemberUserDO(nickname="积分与经验", point=0, experience=0, tag_ids=[])
        session.add(user)
        await session.flush()
        return user.id


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def level_id(member_app):
    async with asyncio.timeout(15), _transaction(member_app) as (_, session):
        level = MemberLevelDO(
            name="百点等级",
            level=1,
            experience=100,
            discount_percent=95,
            status=StatusEnum.ENABLE.code,
        )
        session.add(level)
        await session.flush()
        return level.id


async def _credit(container, user_id):
    await container.get(MemberPointAccountService).add_point(
        MemberPointOperateBO(user_id=user_id, point=100, biz_type=_ORDER_GIVE, biz_id="credit")
    )


async def _race(app, change, first, second):
    ready = asyncio.Barrier(2)

    async def run(value):
        async with _transaction(app) as (container, session):
            # 两个事务都实际取到连接后再同时发起业务操作。
            connection_id = await session.scalar(select(func.connection_id()))
            await asyncio.wait_for(ready.wait(), timeout=5)
            await change(container, value)
            return connection_id

    async with asyncio.timeout(15), asyncio.TaskGroup() as tasks:
        left = tasks.create_task(run(first))
        right = tasks.create_task(run(second))
    assert left.result() != right.result()


async def _assert_ledger(session, user_id, *, member, account, points, experience, levels):
    user = await session.execute(
        select(MemberUserDO.point, MemberUserDO.experience, MemberUserDO.level_id).where(
            MemberUserDO.id == user_id
        )
    )
    assert user.one() == member
    accounts = await session.execute(
        select(
            MemberPointAccountDO.balance,
            MemberPointAccountDO.total_earned,
            MemberPointAccountDO.total_used,
            MemberPointAccountDO.frozen,
            MemberPointAccountDO.total_expired,
        ).where(MemberPointAccountDO.user_id == user_id)
    )
    assert accounts.one_or_none() == account

    # 一次发放后只扣减，经验只增加，按变动后的余额还原顺序，允许任一连接先完成。
    entries = (
        await session.scalars(
            select(MemberPointRecordDO)
            .where(MemberPointRecordDO.user_id == user_id)
            .order_by(MemberPointRecordDO.total_point.desc())
        )
    ).all()
    assert (
        sorted(
            (r.biz_id, r.biz_type, r.action, r.point, r.remaining_point, r.frozen_point)
            for r in entries
        )
        == points
    )
    assert [r.total_point for r in entries] == list(accumulate(r.point for r in entries))

    gains = (
        await session.scalars(
            select(MemberExperienceRecordDO)
            .where(MemberExperienceRecordDO.user_id == user_id)
            .order_by(MemberExperienceRecordDO.total_experience)
        )
    ).all()
    assert sorted((r.biz_id, r.biz_type, r.experience) for r in gains) == experience
    assert [r.total_experience for r in gains] == list(accumulate(r.experience for r in gains))
    changes = await session.execute(
        select(
            MemberLevelRecordDO.level_id,
            MemberLevelRecordDO.level,
            MemberLevelRecordDO.experience,
            MemberLevelRecordDO.user_experience,
        ).where(MemberLevelRecordDO.user_id == user_id)
    )
    assert changes.all() == levels


async def test_mysql_distinct_debits_consume_the_same_batch(member_app, user_id):
    async def debit(container, key):
        await container.get(MemberPointAccountService).reduce_point(
            MemberPointOperateBO(user_id=user_id, point=10, biz_type=_ORDER_USE, biz_id=key)
        )

    async with asyncio.timeout(30):
        async with _transaction(member_app) as (container, _):
            await _credit(container, user_id)
        await _race(member_app, debit, "debit-a", "debit-b")
        async with _transaction(member_app) as (_, session):
            await _assert_ledger(
                session,
                user_id,
                member=(80, 0, None),
                account=(80, 100, 20, 0, 0),
                points=[
                    ("credit", _ORDER_GIVE, MemberPointActionEnum.ADD.code, 100, 80, 0),
                    ("debit-a", _ORDER_USE, MemberPointActionEnum.REDUCE.code, -10, 0, 0),
                    ("debit-b", _ORDER_USE, MemberPointActionEnum.REDUCE.code, -10, 0, 0),
                ],
                experience=[],
                levels=[],
            )


async def test_mysql_distinct_experience_gains_reach_level_together(member_app, user_id, level_id):
    biz = MemberExperienceBizTypeEnum.ORDER_GIVE

    async def earn(container, amount):
        await container.get(MemberLevelService).add_experience(
            user_id, amount, biz, f"gain-{amount}"
        )

    async with asyncio.timeout(30):
        async with _transaction(member_app) as (container, _):
            await _credit(container, user_id)
        await _race(member_app, earn, 40, 60)
        async with _transaction(member_app) as (_, session):
            await _assert_ledger(
                session,
                user_id,
                member=(100, 100, level_id),
                account=(100, 100, 0, 0, 0),
                points=[("credit", _ORDER_GIVE, MemberPointActionEnum.ADD.code, 100, 100, 0)],
                experience=[("gain-40", biz.code, 40), ("gain-60", biz.code, 60)],
                levels=[(level_id, 1, 100, 100)],
            )


async def test_mysql_outer_rollback_removes_first_account_and_all_records(
    member_app, user_id, level_id
):
    async def check_empty():
        async with _transaction(member_app) as (_, session):
            with member_app.state.database.options(include_deleted=True):
                await _assert_ledger(
                    session,
                    user_id,
                    member=(0, 0, None),
                    account=None,
                    points=[],
                    experience=[],
                    levels=[],
                )
            return await session.scalar(select(func.connection_id()))

    async with asyncio.timeout(30):
        with pytest.raises(RuntimeError, match="^撤销首次建账$"):
            async with _transaction(member_app) as (container, session):
                # 首次建账前不做其他写入，以免提前开启物理事务而掩盖保存点问题。
                await _credit(container, user_id)
                biz = MemberExperienceBizTypeEnum.ORDER_GIVE
                await container.get(MemberLevelService).add_experience(user_id, 100, biz, "gain")
                await _assert_ledger(
                    session,
                    user_id,
                    member=(100, 100, level_id),
                    account=(100, 100, 0, 0, 0),
                    points=[("credit", _ORDER_GIVE, MemberPointActionEnum.ADD.code, 100, 100, 0)],
                    experience=[("gain", biz.code, 100)],
                    levels=[(level_id, 1, 100, 100)],
                )
                writer = await session.scalar(select(func.connection_id()))
                observer = await asyncio.create_task(check_empty(), context=Context())
                assert writer != observer
                raise RuntimeError("撤销首次建账")
        await check_empty()
