from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.exception import ConfigurationException
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)

BACKEND_ROOT = Path(__file__).resolve().parents[3] / "dushan-backend"
MEMBER_ROOT = BACKEND_ROOT / "module_member"


def _shanghai_dates() -> DateUtils:
    return DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))


@pytest.mark.unit
def test_growth_enum_codes_match_spec():
    """核对成长激励域四组枚举编码严格对齐规格 §2.5。"""
    assert MemberPointExpireTypeEnum.choices() == [
        (0, "永不过期"),
        (1, "固定天数"),
        (2, "固定月数"),
        (3, "年底清零"),
    ]
    assert MemberPointActionEnum.choices() == [
        (1, "获取"),
        (2, "扣减"),
        (3, "过期"),
        (4, "冻结"),
        (5, "解冻"),
    ]
    assert MemberPointBizTypeEnum.choices() == [
        (1, "签到"),
        (2, "管理员修改"),
        (11, "订单积分抵扣"),
        (12, "订单积分抵扣退还"),
        (13, "订单积分奖励"),
        (14, "订单积分奖励退还"),
        (21, "积分过期"),
    ]
    assert MemberExperienceBizTypeEnum.choices() == [
        (0, "管理员调整"),
        (1, "邀新奖励"),
        (4, "签到奖励"),
        (5, "抽奖奖励"),
        (11, "下单奖励"),
        (12, "下单退款"),
    ]


@pytest.mark.unit
def test_calculate_expire_time_never_and_non_positive():
    """永不过期返回 None，固定天/月数值非正时抛出配置异常。"""
    dates = _shanghai_dates()
    now = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)

    assert (
        MemberPointAccountServiceImpl.calculate_expire_time(
            now, dates, MemberPointExpireTypeEnum.NEVER.code, 30
        )
        is None
    )
    with pytest.raises(ConfigurationException):
        MemberPointAccountServiceImpl.calculate_expire_time(
            now, dates, MemberPointExpireTypeEnum.FIXED_DAYS.code, 0
        )
    with pytest.raises(ConfigurationException):
        MemberPointAccountServiceImpl.calculate_expire_time(
            now, dates, MemberPointExpireTypeEnum.FIXED_MONTHS.code, 0
        )


@pytest.mark.unit
def test_calculate_expire_time_fixed_days_shanghai_cross_day_month_year():
    """固定天数按 Asia/Shanghai 本地日历日计算，覆盖跨天、跨月、年底边界。"""
    dates = _shanghai_dates()
    assert dates.get_timezone_name() == "Asia/Shanghai"

    # UTC 2026-03-01 16:30 == Asia/Shanghai 2026-03-02 00:30（跨天边界）
    # +1 天 -> 上海 2026-03-03 23:59:59 -> UTC naive 2026-03-03 15:59:59
    cross_day = datetime(2026, 3, 1, 16, 30, 0, tzinfo=UTC)
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        cross_day, dates, MemberPointExpireTypeEnum.FIXED_DAYS.code, 1
    ) == datetime(2026, 3, 3, 15, 59, 59)

    # UTC 2026-01-30 17:00 == Asia/Shanghai 2026-01-31 01:00（跨月）
    # +1 天 -> 上海 2026-02-01 23:59:59 -> UTC naive 2026-02-01 15:59:59
    cross_month = datetime(2026, 1, 30, 17, 0, 0, tzinfo=UTC)
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        cross_month, dates, MemberPointExpireTypeEnum.FIXED_DAYS.code, 1
    ) == datetime(2026, 2, 1, 15, 59, 59)

    # UTC 2026-12-31 15:30 == Asia/Shanghai 2026-12-31 23:30（年底）
    # +1 天 -> 上海 2027-01-01 23:59:59 -> UTC naive 2027-01-01 15:59:59
    cross_year = datetime(2026, 12, 31, 15, 30, 0, tzinfo=UTC)
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        cross_year, dates, MemberPointExpireTypeEnum.FIXED_DAYS.code, 1
    ) == datetime(2027, 1, 1, 15, 59, 59)


@pytest.mark.unit
def test_calculate_expire_time_fixed_months_calendar_monthrange_boundaries():
    """固定月数使用 calendar.monthrange，覆盖平年/闰年 2 月、月底截断及跨年。"""
    dates = _shanghai_dates()

    # UTC 2026-01-30 16:30 == 上海 2026-01-31 00:30；+1 月 -> 平年 2026-02-28 23:59:59+08:00
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2026, 1, 30, 16, 30, 0, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.FIXED_MONTHS.code,
        1,
    ) == datetime(2026, 2, 28, 15, 59, 59)

    # 闰年：上海 2024-01-31 +1 月 -> 2024-02-29 23:59:59+08:00
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2024, 1, 31, 4, 0, 0, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.FIXED_MONTHS.code,
        1,
    ) == datetime(2024, 2, 29, 15, 59, 59)

    # 3 月 31 日 +1 月 -> 4 月 30 日
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2026, 3, 31, 2, 0, 0, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.FIXED_MONTHS.code,
        1,
    ) == datetime(2026, 4, 30, 15, 59, 59)

    # 跨年：上海 2026-11-30 +2 月 -> 2027-01-30 23:59:59+08:00
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2026, 11, 30, 2, 0, 0, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.FIXED_MONTHS.code,
        2,
    ) == datetime(2027, 1, 30, 15, 59, 59)


@pytest.mark.unit
def test_calculate_expire_time_end_of_year_shanghai_boundary():
    """年底清零按 Asia/Shanghai 本地年份取 12-31 23:59:59，UTC 16:00 起进入次年。"""
    dates = _shanghai_dates()

    # UTC 2026-12-31 15:59:58 == 上海 2026-12-31 23:59:58 -> 2026 年底清零
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2026, 12, 31, 15, 59, 58, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.END_OF_YEAR.code,
        0,
    ) == datetime(2026, 12, 31, 15, 59, 59)

    # UTC 2026-12-31 16:00:00 == 上海 2027-01-01 00:00:00 -> 2027 年底清零
    assert MemberPointAccountServiceImpl.calculate_expire_time(
        datetime(2026, 12, 31, 16, 0, 0, tzinfo=UTC),
        dates,
        MemberPointExpireTypeEnum.END_OF_YEAR.code,
        0,
    ) == datetime(2027, 12, 31, 15, 59, 59)


@pytest.mark.unit
def test_no_python_dateutil_dependency_in_module_member():
    """核实 module_member 不再导入 python-dateutil。"""
    for path in sorted(MEMBER_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("dateutil"), f"{path} 不得导入 {node.module}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("dateutil"), f"{path} 不得导入 {alias.name}"


@pytest.mark.unit
def test_growth_models_public_data_and_comments():
    """会员和 8 张成长表均声明公开数据范围，表和列注释完整。"""
    models = (
        MemberUserDO,
        MemberConfigDO,
        MemberLevelDO,
        MemberLevelRecordDO,
        MemberExperienceRecordDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberSignInConfigDO,
        MemberSignInRecordDO,
    )
    for model in models:
        table = model.__table__
        assert table.comment, f"{table.name} 缺少表注释"
        for col in table.columns:
            assert col.comment, f"{table.name}.{col.name} 缺少列注释"
        for fk in table.foreign_keys:
            assert fk.onupdate is None, f"{table.name} 禁止声明 ON UPDATE 级联"

    registry = DataPermissionRegistry(models)
    for model in models:
        assert registry.require(model.__table__).public
