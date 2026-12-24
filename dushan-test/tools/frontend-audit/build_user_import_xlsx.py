"""根据实时下载的用户导入模板生成本轮确定性 XLSX 夹具文件。"""

from __future__ import annotations

import argparse
import io
import os
import sys
import uuid
from pathlib import Path

import openpyxl

REQUIRED_HEADERS: tuple[str, ...] = (
    "用户账号",
    "用户昵称",
    "部门编号",
    "用户邮箱",
    "手机号码",
    "性别",
    "状态",
)


def _locate_header_columns(sheet) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for col_index in range(1, sheet.max_column + 1):
        raw = sheet.cell(row=1, column=col_index).value
        if raw is None:
            continue
        title = str(raw).strip()
        if title:
            header_map[title] = col_index
    missing = [title for title in REQUIRED_HEADERS if title not in header_map]
    if missing:
        raise ValueError(f"用户导入模板缺少预期表头列：{', '.join(missing)}")
    return header_map


def _write_single_row_fixture(
    template: bytes,
    target_path: Path,
    row_values: dict[str, object],
) -> None:
    source = openpyxl.load_workbook(io.BytesIO(template), read_only=True)
    try:
        if source.active is None:
            raise ValueError("用户导入模板缺少活动工作表")
        header_map = _locate_header_columns(source.active)
    finally:
        source.close()

    # 只使用实测表头位置，不复制上游工作表数据、隐藏页或文档属性。
    workbook = openpyxl.Workbook()
    try:
        sheet = workbook.active
        for title, column in header_map.items():
            if title in REQUIRED_HEADERS:
                sheet.cell(row=1, column=column, value=title)
        for title, value in row_values.items():
            col_index = header_map[title]
            sheet.cell(row=2, column=col_index, value=value)
        temp_path = (
            target_path.parent / f".{target_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp.xlsx"
        )
        saved = False
        try:
            workbook.save(temp_path)
            os.replace(temp_path, target_path)
            saved = True
        finally:
            if not saved and temp_path.exists():
                temp_path.unlink()
    finally:
        workbook.close()


def generate_user_import_fixtures(
    *,
    template: bytes,
    out_dir: Path,
    import_username: str,
    import_mobile: str,
    replacement_username: str,
    replacement_mobile: str,
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = {
        "user-import.xlsx": {
            "用户账号": import_username,
            "用户昵称": "QA导入用户",
            "部门编号": None,
            "用户邮箱": f"{import_username}@example.com",
            "手机号码": import_mobile,
            "性别": "男",
            "状态": "开启",
        },
        "user-import-replacement.xlsx": {
            "用户账号": replacement_username,
            "用户昵称": "QA替换导入用户",
            "部门编号": None,
            "用户邮箱": f"{replacement_username}@example.com",
            "手机号码": replacement_mobile,
            "性别": "女",
            "状态": "开启",
        },
        "user-import-update.xlsx": {
            "用户账号": import_username,
            "用户昵称": "QA导入更新",
            "部门编号": None,
            "用户邮箱": f"{import_username}@example.com",
            "手机号码": import_mobile,
            "性别": "女",
            "状态": "开启",
        },
    }
    outputs: dict[str, Path] = {}
    for filename, row_values in specs.items():
        target = out_dir / filename
        _write_single_row_fixture(template, target, row_values)
        outputs[filename] = target
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description="从现行用户导入模板生成确定性导入测试文件")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--import-username", required=True)
    parser.add_argument("--import-mobile", required=True)
    parser.add_argument("--replacement-username", required=True)
    parser.add_argument("--replacement-mobile", required=True)
    args = parser.parse_args()
    generate_user_import_fixtures(
        template=sys.stdin.buffer.read(),
        out_dir=args.out_dir,
        import_username=args.import_username,
        import_mobile=args.import_mobile,
        replacement_username=args.replacement_username,
        replacement_mobile=args.replacement_mobile,
    )


if __name__ == "__main__":
    main()
