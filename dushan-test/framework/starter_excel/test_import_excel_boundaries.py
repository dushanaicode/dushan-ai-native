from io import BytesIO
from types import SimpleNamespace
from typing import Annotated

import openpyxl
import pytest
from pydantic import BaseModel

from fixtures.config_factory import ConfigFactory
from framework.common.page.config.page_settings import PageSettings
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.exception.excel_exception import ExcelException
from framework.starter_excel.model.excel_column import ExcelColumn
from framework.starter_excel.reader.excel_reader import ExcelReader
from framework.starter_excel.writer.excel_writer import ExcelWriter

pytestmark = pytest.mark.unit


class _FalsyValueError(ValueError):
    def __bool__(self) -> bool:
        return False


class _FalsyFailConverter:
    def __init__(self):
        self.calls = 0

    async def to_python(self, value, context):
        self.calls += 1
        if self.calls == 1:
            raise _FalsyValueError("first-falsy-cause")
        if value == "ok":
            return 1
        raise ValueError("second-truthy-cause")

    async def to_excel(self, value, context):
        return value


async def test_excel_reader_preserves_falsy_first_cause_across_conversion_and_validation():
    converter = _FalsyFailConverter()

    class RowModel(BaseModel):
        first: Annotated[int, ExcelColumn("首列", converter=converter)]
        second: Annotated[int, ExcelColumn("次列")]

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["首列", "次列"])
    sheet.append(["bad-1", 10])
    sheet.append(["bad-2", 20])
    sheet.append(["ok", "not-an-int"])
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    upload = SimpleNamespace(
        filename="falsy.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        file=buffer,
    )
    reader = ExcelReader(
        ExcelSettings.model_validate(ConfigFactory.values()["config"]["models"]["excel"])
    )
    with pytest.raises(ExcelException) as caught:
        await reader.read(upload, RowModel)
    assert isinstance(caught.value.__cause__, _FalsyValueError)


async def test_excel_writer_counts_zero_and_false_in_column_widths():
    class FlagRow(BaseModel):
        zero_float_col: Annotated[float, ExcelColumn("Z")]
        false_col: Annotated[bool, ExcelColumn("B")]
        none_col: Annotated[str | None, ExcelColumn("N")]

    excel_settings = ExcelSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["excel"],
            "min_column_width": 1,
        }
    )
    writer = ExcelWriter(excel_settings, ConfigFactory.build(PageSettings, "page"))
    payload = await writer.write(
        "数据",
        FlagRow,
        [FlagRow(zero_float_col=0.0, false_col=False, none_col=None)],
    )
    workbook = openpyxl.load_workbook(payload)
    sheet = workbook.active
    # Header lengths are 1; str(0.0) has len 3 (+3=6), str(False) has len 5 (+3=8),
    # None stays empty so header len 1 (+3=4).
    assert sheet.column_dimensions["A"].width == 6
    assert sheet.column_dimensions["B"].width == 8
    assert sheet.column_dimensions["C"].width == 4
