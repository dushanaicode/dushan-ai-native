from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import StatusEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from module_system.dal.dataobject.dept.post_do import PostDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.dept.post_service_impl import PostServiceImpl

pytestmark = pytest.mark.unit


def _make_post_service(
    *,
    post: PostDO | None = None,
    posts: list[PostDO] | None = None,
    batch_deleted: int = 0,
    relation_referenced: bool = False,
    user_json_referenced: bool = False,
) -> PostServiceImpl:
    service = PostServiceImpl()
    service.post_mapper = SimpleNamespace(
        select_batch_ids=AsyncMock(return_value=posts if posts is not None else []),
        select_by_id=AsyncMock(return_value=post),
        delete_by_id=AsyncMock(),
        delete_by_ids=AsyncMock(return_value=batch_deleted),
    )
    service.user_post_mapper = SimpleNamespace(
        exists_any_post_reference=AsyncMock(return_value=relation_referenced)
    )
    service.user_mapper = SimpleNamespace(
        exists_any_user_with_post_ids=AsyncMock(return_value=user_json_referenced)
    )
    return service


@pytest.mark.parametrize("ids", [[10, 20], [20, 10, 20], []])
async def test_delete_post_batch_loads_once_and_preserves_delete_arguments(ids):
    """批删只加载一次，保持禁用岗位、重复 ID 和空集合的删除语义。"""
    posts = [
        PostDO(id=20, status=StatusEnum.DISABLE.code),
        PostDO(id=10, status=StatusEnum.ENABLE.code),
    ]
    expected_count = len(set(ids))
    service = _make_post_service(posts=posts if ids else [], batch_deleted=expected_count)

    result = await unwrap(PostServiceImpl.delete_post_batch)(service, ids)

    assert result == expected_count
    service.post_mapper.select_batch_ids.assert_awaited_once_with(ids)
    service.post_mapper.select_by_id.assert_not_awaited()
    service.post_mapper.delete_by_ids.assert_awaited_once_with(ids)


@pytest.mark.parametrize("ids", [[30, 10, 20], [10, 30, 20], [10, 20, 30], [30]])
async def test_delete_post_batch_rejects_missing_ids_before_any_delete(ids):
    """任何位置存在不可见或缺失岗位时，整批失败且不执行删除。"""
    service = _make_post_service(posts=[PostDO(id=10), PostDO(id=20)])

    with pytest.raises(ServiceException) as error:
        await unwrap(PostServiceImpl.delete_post_batch)(service, ids)

    assert error.value.error_code == ErrorCodeConstants.POST_NOT_FOUND
    service.post_mapper.select_batch_ids.assert_awaited_once_with(ids)
    service.post_mapper.select_by_id.assert_not_awaited()
    service.post_mapper.delete_by_ids.assert_not_awaited()


@pytest.mark.parametrize(
    ("relation_referenced", "user_json_referenced"),
    [(True, False), (False, True), (True, True)],
)
async def test_delete_post_rejects_when_referenced_in_either_user_post_storage(
    relation_referenced, user_json_referenced
):
    """岗位在用户岗位关系表或用户表岗位数组任一处存在引用时，单删必须拒绝。"""
    service = _make_post_service(
        post=PostDO(id=10, name="研发"),
        relation_referenced=relation_referenced,
        user_json_referenced=user_json_referenced,
    )

    with pytest.raises(ServiceException) as error:
        await unwrap(PostServiceImpl.delete_post)(service, 10)

    assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.post_mapper.delete_by_id.assert_not_awaited()


@pytest.mark.parametrize(
    ("relation_referenced", "user_json_referenced"),
    [(True, False), (False, True)],
)
async def test_delete_post_batch_rejects_whole_batch_when_any_post_is_referenced(
    relation_referenced, user_json_referenced
):
    """批量删除中任一岗位被关系表或用户表引用时，拒绝整批且零删除。"""
    service = _make_post_service(
        posts=[PostDO(id=10, name="研发"), PostDO(id=20, name="测试")],
        relation_referenced=relation_referenced,
        user_json_referenced=user_json_referenced,
    )

    with pytest.raises(ServiceException) as error:
        await unwrap(PostServiceImpl.delete_post_batch)(service, [10, 20])

    assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.post_mapper.delete_by_ids.assert_not_awaited()


async def test_delete_post_allows_when_unreferenced_in_both_storages():
    """两处均无员工引用时允许单删。"""
    service = _make_post_service(post=PostDO(id=10, name="闲置岗位"))

    await unwrap(PostServiceImpl.delete_post)(service, 10)

    service.user_post_mapper.exists_any_post_reference.assert_awaited_once_with({10})
    service.user_mapper.exists_any_user_with_post_ids.assert_awaited_once_with({10})
    service.post_mapper.delete_by_id.assert_awaited_once_with(10)
