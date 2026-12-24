import pytest
from pydantic import ValidationError

from module_system.controller.admin.dict.vo.data.dict_data_save_req_vo import DictDataSaveReqVO
from module_system.controller.admin.dict.vo.type.dict_type_save_req_vo import DictTypeSaveReqVO

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("bad_type", ["", "   "])
def test_dict_type_rejects_empty_or_blank_type(bad_type):
    with pytest.raises(ValidationError) as caught:
        DictTypeSaveReqVO.model_validate({"name": "测试字典", "type": bad_type, "status": 1})

    assert any(error["loc"] == ("type",) for error in caught.value.errors())


def test_dict_type_overlong_type_message_has_no_duplicate_word():
    with pytest.raises(ValidationError) as caught:
        DictTypeSaveReqVO.model_validate({"name": "测试字典", "type": "a" * 101, "status": 1})

    messages = [error["msg"] for error in caught.value.errors()]
    assert any("长度不能超过 100 个字符" in msg for msg in messages)
    assert all("类型类型" not in msg for msg in messages)


def test_dict_type_remark_enforces_500_char_limit():
    valid = DictTypeSaveReqVO.model_validate(
        {"name": "测试字典", "type": "demo_type", "status": 1, "remark": "a" * 500}
    )
    assert len(valid.remark or "") == 500
    assert (
        DictTypeSaveReqVO.model_validate(
            {"name": "测试字典", "type": "demo_type", "status": 1, "remark": None}
        ).remark
        is None
    )

    with pytest.raises(ValidationError) as caught:
        DictTypeSaveReqVO.model_validate(
            {"name": "测试字典", "type": "demo_type", "status": 1, "remark": "a" * 501}
        )

    assert any(error["loc"] == ("remark",) for error in caught.value.errors())


def test_dict_data_remark_enforces_500_char_limit():
    base = {
        "sort": 1,
        "label": "选项一",
        "value": "1",
        "dictType": "demo_type",
        "status": 1,
    }
    valid = DictDataSaveReqVO.model_validate({**base, "remark": "a" * 500})
    assert len(valid.remark or "") == 500
    assert DictDataSaveReqVO.model_validate({**base, "remark": None}).remark is None

    with pytest.raises(ValidationError) as caught:
        DictDataSaveReqVO.model_validate({**base, "remark": "a" * 501})

    assert any(error["loc"] == ("remark",) for error in caught.value.errors())
