import pytest

from framework.starter_di.core.dependency_plan import DependencyPlan
from framework.starter_di.decorators.inject import Inject
from framework.starter_di.definitions.constants.di_error_codes import DiErrorCodes
from framework.starter_di.exception.di_exception import DiException

pytestmark = pytest.mark.unit


class _Dep:
    pass


def test_field_string_annotation_with_unloaded_module_fails_with_namespace_error():
    class MissingModuleField:
        dep: "_Dep" = Inject()

    MissingModuleField.__module__ = "nonexistent_di_module_probe"
    with pytest.raises(DiException) as caught:
        DependencyPlan.build(MissingModuleField)
    assert caught.value.error_code == DiErrorCodes.INVALID_DEFINITION
    assert "字段 dep" in str(caught.value)
    assert "未加载" in str(caught.value)


def test_constructor_string_annotation_without_globals_fails_with_namespace_error():
    class CallableInit:
        def __call__(self, instance, dep: "_Dep"):
            pass

    class MissingGlobalsCtor:
        __init__ = CallableInit()

    with pytest.raises(DiException) as caught:
        DependencyPlan.build(MissingGlobalsCtor)
    assert caught.value.error_code == DiErrorCodes.INVALID_DEFINITION
    assert "构造参数 dep" in str(caught.value)
    assert "命名空间" in str(caught.value)


def test_already_resolved_annotations_do_not_require_module_or_globals():
    class ResolvedFieldAndCtor:
        dep: _Dep = Inject()

        def __init__(self, item: _Dep, items: list[_Dep]):
            self.item = item
            self.items = items

    ResolvedFieldAndCtor.__module__ = "nonexistent_di_module_probe"
    plan = DependencyPlan.build(ResolvedFieldAndCtor)
    assert plan.fields == (("dep", _Dep),)
    assert plan.keyword == (("item", _Dep), ("items", list[_Dep]))
