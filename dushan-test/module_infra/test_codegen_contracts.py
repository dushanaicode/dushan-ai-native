import ast
from pathlib import PurePosixPath

import pytest

from module_infra.dal.dataobject.codegen.codegen_column_do import CodegenColumnDO
from module_infra.dal.dataobject.codegen.codegen_table_do import CodegenTableDO
from module_infra.util.codegen.codegen_builder_utils import CodegenBuilderUtils
from module_infra.util.codegen.codegen_engine_utils import CodegenEngineUtils


@pytest.mark.parametrize(
    "class_name,file_name",
    [
        ("DictData", "dict_data"),
        ("DictDataDO", "dict_data_do"),
        ("DictDataPageReqVO", "dict_data_page_req_vo"),
        ("OAuth2", "oauth2"),
        ("OAuth2DO", "oauth2_do"),
        ("OAuth2Client", "oauth2_client"),
        ("OAuth2ClientListReqVO", "oauth2_client_list_req_vo"),
        ("HTTPServer", "http_server"),
        ("HTTP", "http"),
        ("HTTPDO", "http_do"),
        ("UserID", "user_id"),
        ("UserIDDO", "user_id_do"),
    ],
)
def test_codegen_class_name_to_file_name(class_name, file_name):
    assert CodegenBuilderUtils.to_class_file_name(class_name) == file_name


def _imports(code):
    return {
        (node.module, name.name)
        for node in ast.parse(code).body
        if isinstance(node, ast.ImportFrom)
        for name in node.names
    }


@pytest.mark.parametrize("frontend", [0, 1])
@pytest.mark.parametrize("template", [1, 2, 15])
@pytest.mark.parametrize(
    "class_name,class_file_name",
    [("DictData", "dict_data"), ("OAuth2", "oauth2"), ("HTTP", "http"), ("UserID", "user_id")],
)
def test_native_codegen_variants_keep_types_and_safe_metadata(
    template, frontend, class_name, class_file_name
):
    table = CodegenTableDO(
        id=1,
        table_name="sample_record",
        module_name="sample",
        business_name="record",
        class_name=class_name,
        table_comment='Text "quoted"',
        class_comment='Text "quoted"',
        author="test",
        template_type=template,
        front_type=frontend,
        enable_export=True,
        tree_parent_column_id=3,
        tree_name_column_id=2,
        parent_menu_id=0,
    )
    columns = []
    for index, (name, field_type, data_type) in enumerate(
        [
            ("id", "int", "bigint"),
            ("name", "str", "varchar"),
            ("parent_id", "int", "bigint"),
            ("active_key", "int", "smallint"),
        ],
        1,
    ):
        columns.append(
            CodegenColumnDO(
                type_metadata_synced=True,
                id=index,
                table_id=1,
                column_name=name,
                field_name=name,
                column_comment='A "description"',
                field_type=field_type,
                data_type=data_type,
                column_size=50,
                primary_key=name == "id",
                nullable=name == "active_key",
                create_operation=name != "id",
                update_operation=name != "id",
                list_operation=False,
                list_operation_result=True,
                dict_type=None,
                html_type="input",
                computed_expression="CASE WHEN deleted=0 THEN 1 ELSE NULL END"
                if name == "active_key"
                else None,
                computed_persisted=False if name == "active_key" else None,
            )
        )
    sub = []
    if template == 15:
        child = CodegenTableDO(
            id=2,
            table_name="sample_child",
            module_name="sample",
            business_name="child",
            class_name="ChildItem",
            table_comment="Child",
            class_comment="Child",
        )
        foreign = CodegenColumnDO(
            type_metadata_synced=True,
            id=11,
            table_id=2,
            column_name="record_id",
            field_name="record_id",
            column_comment="Record",
            field_type="int",
            data_type="bigint",
            nullable=False,
            primary_key=False,
            computed_expression=None,
        )
        sub = [
            {
                "table": child,
                "columns": [columns[0], foreign, columns[3]],
                "sub_join_column": foreign,
                "sub_join_many": True,
            }
        ]
    output = CodegenEngineUtils().generate(table, columns, sub_tables=sub)
    assert len(output) >= 14
    names = [item["filePath"] for item in output]
    assert len(names) == len(set(names))
    python_classes = {}
    python_routers = {}
    python_imports = []
    for item in output:
        assert not item["filePath"].startswith("/") and ".." not in item["filePath"].split("/")
        if item["filePath"].endswith(".py"):
            tree = ast.parse(item["code"])
            classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
            assert len(classes) == 1, item["filePath"]
            if item["filePath"].endswith("_do.py"):
                model = item["code"]
                assert f"class {classes[0].name}(BaseDO):" in model
                assert "@public_data()" in model and "Computed(" in model
                assert "Index(" not in model
                fields = {
                    node.target.id for node in classes[0].body if isinstance(node, ast.AnnAssign)
                }
                if classes[0].name == "ChildItemDO":
                    assert fields == {"record_id", "active_key"}
                else:
                    assert classes[0].name == f"{class_name}DO"
                    assert fields == {"name", "parent_id", "active_key"}
            assert (
                CodegenBuilderUtils.to_class_file_name(classes[0].name)
                == PurePosixPath(item["filePath"]).stem
            )
            module = item["filePath"].removesuffix(".py").replace("/", ".")
            python_classes[module] = classes[0].name
            python_routers[module] = {
                target.id
                for node in tree.body
                if isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "APIRouter"
                for target in node.targets
                if isinstance(target, ast.Name)
            }
            python_imports.extend(
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("module_sample.")
            )
            assert "dal.mysql" not in item["code"]
            assert "SecurityDependencies" not in item["code"]
    for node in python_imports:
        assert node.module in python_classes
        assert {name.name for name in node.names} <= {
            python_classes[node.module],
            *python_routers[node.module],
        }
    query_kind = "list" if template == 2 else "page"
    vo_directory = "module_sample/controller/admin/record/vo"
    if template == 15:
        vo_directory += f"/{class_file_name}"
    python_paths = {
        f"module_sample/dal/dataobject/record/{class_file_name}_do.py",
        f"module_sample/dal/mapper/record/{class_file_name}_mapper.py",
        f"module_sample/service/record/{class_file_name}_service.py",
        f"module_sample/service/record/{class_file_name}_service_impl.py",
        f"module_sample/controller/admin/record/{class_file_name}_controller.py",
        f"{vo_directory}/{class_file_name}_save_req_vo.py",
        f"{vo_directory}/{class_file_name}_resp_vo.py",
        f"{vo_directory}/{class_file_name}_{query_kind}_req_vo.py",
    }
    if template != 2:
        python_paths.add(f"{vo_directory}/{class_file_name}_export_req_vo.py")
    assert "frontend/api/sample/record/index.ts" in names
    assert "sql/record_table.sql" in names
    if template == 15:
        python_paths.update(
            {
                "module_sample/dal/dataobject/child/child_item_do.py",
                "module_sample/dal/mapper/child/child_item_mapper.py",
                "module_sample/controller/admin/record/child_item_controller.py",
                "module_sample/controller/admin/record/vo/child_item/child_item_resp_vo.py",
            }
        )
    assert {name for name in names if name.endswith(".py")} == python_paths
    request = next(
        item["code"]
        for item in output
        if item["filePath"].endswith(f"/{class_file_name}_save_req_vo.py")
    )
    assert "active_key:" not in request and "SnowflakeReferenceInput" in request
    controller = next(
        item["code"]
        for item in output
        if item["filePath"].endswith(f"/{class_file_name}_controller.py")
    )
    assert ("framework.common.schemas.request", "IdListReqVO") in _imports(controller)
    assert "from framework.starter_web.public import" in controller
    assert "realm=SecurityRealm.ACCOUNT" in controller
    assert "from framework.starter_web.routing.route_policy import" not in controller
    mapper = next(
        item["code"]
        for item in output
        if item["filePath"].endswith(f"/{class_file_name}_mapper.py")
    )
    assert "from framework.starter_database.public import" in mapper
    assert "from framework.starter_di.public import" in mapper
    service_impl = next(
        item["code"]
        for item in output
        if item["filePath"].endswith(f"/{class_file_name}_service_impl.py")
    )
    assert "from framework.starter_database.public import" in service_impl
    assert "from framework.starter_di.public import" in service_impl
    assert f"record_mapper: {class_name}Mapper" in service_impl
    if template == 15:
        assert "child_mapper: ChildItemMapper" in service_impl
        assert "self.child_mapper.select_list_by_record_id" in service_impl
    service = next(
        item["code"]
        for item in output
        if item["filePath"].endswith(f"/{class_file_name}_service.py")
    )
    for code in (controller, mapper, service, service_impl):
        if template == 2:
            assert f"{class_name}PageReqVO" not in code
        else:
            assert (
                f"{vo_directory.replace('/', '.')}.{class_file_name}_page_req_vo",
                f"{class_name}PageReqVO",
            ) in _imports(code)
    if template == 2:
        assert "await service.get_record_list()" in controller
        assert "async def get_record_list(self)" in ast.unparse(ast.parse(service))
        assert "await self.record_mapper.select_list()" in service_impl
        assert "async def select_list(self)" in ast.unparse(ast.parse(mapper))
    tree = ast.parse(controller)
    batch = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "delete_list"
    )
    assert ast.unparse(batch.args.args[0].annotation) == "IdListReqVO"
    assert ast.unparse(batch.args.defaults[0]) == "Query()"
    assert "service.delete_record_batch(req_vo.ids)" in ast.unparse(batch)
    api = next(
        item["code"]
        for item in output
        if "/api/" in item["filePath"] and item["filePath"].endswith(".ts")
    )
    assert "params: { ids }, paramsSerializer: 'repeat'" in " ".join(api.split())
    assert "ids.join" not in api and "ids.split" not in controller


async def test_codegen_import_rejects_duplicate_and_empty_column_tables_without_partial_insert():
    """批量导入代码生成表前整批预检，重复表、同批重名或无字段表直接拒绝且零写入。"""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from framework.common.exception import ServiceException
    from module_infra.controller.admin.codegen.vo.codegen_create_list_req_vo import (
        CodegenCreateListReqVO,
    )
    from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
    from module_infra.service.codegen.codegen_service_impl import CodegenServiceImpl

    sample_col = {
        "column_name": "id",
        "column_comment": "编号",
        "data_type": "bigint",
        "column_key": "PRI",
        "is_nullable": False,
        "column_size": None,
        "numeric_precision": None,
        "numeric_scale": None,
        "type_metadata_synced": True,
        "computed_expression": None,
        "computed_persisted": None,
    }

    def make_service(*, existing_names=frozenset(), empty_names=frozenset()):
        service = CodegenServiceImpl()
        service.data_source_config_service = SimpleNamespace(
            get_data_source_config=AsyncMock(return_value=SimpleNamespace(id=1))
        )
        service.codegen_table_mapper = SimpleNamespace(
            select_by_table_name_and_data_source=AsyncMock(
                side_effect=lambda name, _ds: (
                    SimpleNamespace(id=99) if name in existing_names else None
                )
            ),
            insert=AsyncMock(),
        )
        service.codegen_column_mapper = SimpleNamespace(insert=AsyncMock())
        service.db_schema_reader = SimpleNamespace(
            get_table_columns=AsyncMock(
                side_effect=lambda _ds, name: [] if name in empty_names else [sample_col]
            ),
            get_table_comment=AsyncMock(return_value="测试表"),
        )
        return service

    # 1. 第二张表已导入：第一张表也不得写入
    svc_dup = make_service(existing_names={"t_old"})
    with pytest.raises(ServiceException) as exc_dup:
        await CodegenServiceImpl.create_codegen_list.__wrapped__(
            svc_dup,
            CodegenCreateListReqVO(data_source_config_id="1", table_names=["t_new", "t_old"]),
        )
    assert exc_dup.value.error_code is ErrorCodeConstants.CODEGEN_IMPORT_TABLE_EXISTS
    svc_dup.codegen_table_mapper.insert.assert_not_awaited()

    # 2. 同批表名重复：直接拒绝
    svc_same = make_service()
    with pytest.raises(ServiceException) as exc_same:
        await CodegenServiceImpl.create_codegen_list.__wrapped__(
            svc_same,
            CodegenCreateListReqVO(data_source_config_id="1", table_names=["t_a", "t_a"]),
        )
    assert exc_same.value.error_code is ErrorCodeConstants.CODEGEN_IMPORT_TABLE_EXISTS
    svc_same.codegen_table_mapper.insert.assert_not_awaited()

    # 3. 第二张表反射无字段：整批拒绝且零写入
    svc_empty = make_service(empty_names={"t_missing"})
    with pytest.raises(ServiceException) as exc_empty:
        await CodegenServiceImpl.create_codegen_list.__wrapped__(
            svc_empty,
            CodegenCreateListReqVO(data_source_config_id="1", table_names=["t_ok", "t_missing"]),
        )
    assert exc_empty.value.error_code is ErrorCodeConstants.CODEGEN_IMPORT_COLUMNS_NULL
    svc_empty.codegen_table_mapper.insert.assert_not_awaited()


def _make_codegen_col(col_id, name, *, table_id=1, field_type="str", data_type="varchar", **extra):
    defaults = dict(
        id=col_id,
        table_id=table_id,
        column_name=name,
        field_name=name,
        column_comment=name,
        field_type=field_type,
        data_type=data_type,
        column_size=64,
        primary_key=name == "id",
        nullable=name != "id",
        create_operation=name != "id",
        update_operation=name != "id",
        list_operation=False,
        list_operation_result=True,
        type_metadata_synced=True,
    )
    defaults.update(extra)
    return CodegenColumnDO(**defaults)


async def test_codegen_preview_and_download_reject_missing_tree_or_sub_relations():
    """树表缺父列/名称列或主子表缺关联列时，预览与下载共用校验同时拒绝。"""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from framework.common.exception import IllegalArgumentException
    from module_infra.service.codegen.codegen_service_impl import CodegenServiceImpl

    base_columns = [
        _make_codegen_col(1, "id", field_type="int", data_type="bigint"),
        _make_codegen_col(2, "name", field_type="str", data_type="varchar"),
        _make_codegen_col(3, "superior_id", field_type="int", data_type="bigint"),
    ]

    # 树表反例：缺配置、列隐藏、同列、错类型、外归属
    tree_bad_cases = [
        (dict(tree_parent_column_id=None, tree_name_column_id=2), base_columns),
        (dict(tree_parent_column_id=3, tree_name_column_id=None), base_columns),
        (dict(tree_parent_column_id=99, tree_name_column_id=2), base_columns),
        (dict(tree_parent_column_id=2, tree_name_column_id=2), base_columns),
        (
            dict(tree_parent_column_id=3, tree_name_column_id=2),
            [
                base_columns[0],
                _make_codegen_col(2, "name", list_operation_result=False),
                base_columns[2],
            ],
        ),
        (
            dict(tree_parent_column_id=3, tree_name_column_id=2),
            [
                base_columns[0],
                base_columns[1],
                _make_codegen_col(3, "superior_id", field_type="str", data_type="varchar"),
            ],
        ),
        (
            dict(tree_parent_column_id=3, tree_name_column_id=2),
            [
                base_columns[0],
                base_columns[1],
                _make_codegen_col(
                    3, "superior_id", table_id=99, field_type="int", data_type="bigint"
                ),
            ],
        ),
    ]
    for table_overrides, cols in tree_bad_cases:
        table = CodegenTableDO(
            id=1,
            table_name="sample_dept",
            module_name="sample",
            business_name="dept",
            class_name="Dept",
            class_comment="部门",
            table_comment="部门",
            template_type=2,
            front_type=0,
            **table_overrides,
        )
        service = CodegenServiceImpl()
        service.codegen_engine = CodegenEngineUtils()
        service.codegen_table_mapper = SimpleNamespace(
            select_by_id=AsyncMock(return_value=table),
            select_list_by_master_table_id=AsyncMock(return_value=[]),
        )
        service.codegen_column_mapper = SimpleNamespace(
            select_list_by_table_id=AsyncMock(return_value=cols)
        )
        with pytest.raises(IllegalArgumentException):
            await service.preview_codegen(1)
        with pytest.raises(IllegalArgumentException):
            await service.download_codegen(1)

    # 主子表反例：无子表、子表缺 sub_join_column_id、关联列不属于子表、子表缺描述
    master = CodegenTableDO(
        id=1,
        table_name="sample_order",
        module_name="sample",
        business_name="order",
        class_name="Order",
        class_comment="订单",
        table_comment="订单",
        template_type=15,
        front_type=0,
    )
    child_missing_join = CodegenTableDO(
        id=2,
        table_name="sample_order_item",
        module_name="sample",
        business_name="order_item",
        class_name="OrderItem",
        class_comment="订单明细",
        table_comment="订单明细",
        master_table_id=1,
        sub_join_column_id=None,
    )
    child_wrong_join = CodegenTableDO(
        id=2,
        table_name="sample_order_item",
        module_name="sample",
        business_name="order_item",
        class_name="OrderItem",
        class_comment="订单明细",
        table_comment="订单明细",
        master_table_id=1,
        sub_join_column_id=888,
    )
    child_no_comment = CodegenTableDO(
        id=2,
        table_name="sample_order_item",
        module_name="sample",
        business_name="order_item",
        class_name="OrderItem",
        class_comment="",
        table_comment="",
        master_table_id=1,
        sub_join_column_id=12,
    )
    child_cols = [
        _make_codegen_col(11, "id", table_id=2, field_type="int", data_type="bigint"),
        _make_codegen_col(12, "order_id", table_id=2, field_type="int", data_type="bigint"),
    ]
    for sub_list in ([], [child_missing_join], [child_wrong_join], [child_no_comment]):
        service = CodegenServiceImpl()
        service.codegen_engine = CodegenEngineUtils()
        service.codegen_table_mapper = SimpleNamespace(
            select_by_id=AsyncMock(return_value=master),
            select_list_by_master_table_id=AsyncMock(return_value=sub_list),
        )
        service.codegen_column_mapper = SimpleNamespace(
            select_list_by_table_id=AsyncMock(
                side_effect=lambda tid: base_columns if tid == 1 else child_cols
            )
        )
        with pytest.raises(IllegalArgumentException):
            await service.preview_codegen(1)
        with pytest.raises(IllegalArgumentException):
            await service.download_codegen(1)


async def test_codegen_sub_docstring_author_and_generated_detail_raises_when_missing(
    module_package,
):
    """缺作者不虚构身份、子表描述完整保留列表后缀、生成详情缺行报不存在而非成功空值。"""
    import importlib
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from framework.common.exception import IllegalArgumentException

    table = CodegenTableDO(
        id=1,
        table_name="sample_invoice",
        module_name="sample_detail_chk",
        business_name="invoice",
        class_name="Invoice",
        class_comment="账单",
        table_comment="账单",
        author=None,
        template_type=15,
        front_type=0,
    )
    columns = [
        _make_codegen_col(1, "id", field_type="int", data_type="bigint"),
        _make_codegen_col(2, "title", field_type="str", data_type="varchar"),
    ]
    child = CodegenTableDO(
        id=2,
        table_name="sample_invoice_line",
        module_name="sample_detail_chk",
        business_name="invoice_line",
        class_name="InvoiceLine",
        class_comment="",
        table_comment="账单明细",
        master_table_id=1,
        sub_join_column_id=12,
    )
    join_col = _make_codegen_col(12, "invoice_id", table_id=2, field_type="int", data_type="bigint")
    child_cols = [
        _make_codegen_col(11, "id", table_id=2, field_type="int", data_type="bigint"),
        join_col,
    ]
    engine = CodegenEngineUtils()
    ctx = engine._build_context(
        table,
        columns,
        sub_tables=[{"table": child, "columns": child_cols, "sub_join_column": join_col}],
    )
    assert ctx["author"] is None

    files = engine.generate(
        table,
        columns,
        sub_tables=[{"table": child, "columns": child_cols, "sub_join_column": join_col}],
    )
    by_path = {item["filePath"]: item["code"] for item in files}
    service_code = by_path["module_sample_detail_chk/service/invoice/invoice_service.py"]
    service_impl_code = by_path["module_sample_detail_chk/service/invoice/invoice_service_impl.py"]
    assert "根据账单编号获取账单明细列表" in service_code
    assert "根据账单编号获取账单明细列表" in service_impl_code
    assert "NotImplementedError" not in service_impl_code

    package = "module_sample_detail_chk"
    py_files = {
        path.removeprefix(f"{package}/"): code
        for path, code in by_path.items()
        if path.endswith(".py")
    }
    module_package(package, files=py_files)
    controller_mod = importlib.import_module(
        f"{package}.controller.admin.invoice.invoice_controller"
    )
    stub_service = SimpleNamespace(get_invoice=AsyncMock(return_value=None))
    with pytest.raises(IllegalArgumentException, match="账单不存在"):
        await controller_mod.InvoiceController.get(id=999, service=stub_service)


def test_codegen_sub_table_comment_fallback_and_foreign_join_table_id_validation():
    """子表空白 class_comment 不误杀合法 table_comment；直调引擎必须拒绝外表的关联列 table_id。"""
    from framework.common.exception import IllegalArgumentException

    master = CodegenTableDO(
        id=1,
        table_name="sample_order",
        module_name="sample_edge",
        business_name="order",
        class_name="SampleOrder",
        class_comment="销售订单",
        table_comment="销售订单",
        template_type=15,
        front_type=0,
    )
    master_cols = [
        _make_codegen_col(1, "id", table_id=1, field_type="int", data_type="bigint"),
        _make_codegen_col(2, "code", table_id=1, field_type="str", data_type="varchar"),
    ]
    valid_child = CodegenTableDO(
        id=2,
        table_name="sample_order_line",
        module_name="sample_edge",
        business_name="order_line",
        class_name="SampleOrderLine",
        class_comment="   ",
        table_comment=" 订单行 ",
        master_table_id=1,
        sub_join_column_id=12,
    )
    valid_join = _make_codegen_col(12, "order_id", table_id=2, field_type="int", data_type="bigint")
    valid_child_cols = [
        _make_codegen_col(11, "id", table_id=2, field_type="int", data_type="bigint"),
        valid_join,
    ]
    engine = CodegenEngineUtils()

    # 1. 空白 class_comment 回落到非空白 table_comment，正常生成且去掉首尾空白
    files = engine.generate(
        master,
        master_cols,
        sub_tables=[
            {"table": valid_child, "columns": valid_child_cols, "sub_join_column": valid_join}
        ],
    )
    by_path = {item["filePath"]: item["code"] for item in files}
    assert (
        "根据销售订单编号获取订单行列表"
        in by_path["module_sample_edge/service/order/sample_order_service.py"]
    )
    assert (
        "根据销售订单编号获取订单行列表"
        in by_path["module_sample_edge/service/order/sample_order_service_impl.py"]
    )

    # 2. class_comment 与 table_comment 皆为空白时拒绝生成
    blank_child = CodegenTableDO(
        id=2,
        table_name="sample_order_line",
        module_name="sample_edge",
        business_name="order_line",
        class_name="SampleOrderLine",
        class_comment="   ",
        table_comment="\t  ",
        master_table_id=1,
        sub_join_column_id=12,
    )
    with pytest.raises(IllegalArgumentException) as raised:
        engine.generate(
            master,
            master_cols,
            sub_tables=[
                {"table": blank_child, "columns": valid_child_cols, "sub_join_column": valid_join}
            ],
        )
    assert raised.value.message_key == "infra.codegen.child_description"
    assert raised.value.format_args == [blank_child.table_name]

    # 3. 直调引擎传入外表的关联列（sub_join_column.table_id=999 != sub_table.id=2）必须拒绝
    foreign_join = _make_codegen_col(
        12, "order_id", table_id=999, field_type="int", data_type="bigint"
    )
    foreign_child_cols = [
        _make_codegen_col(11, "id", table_id=2, field_type="int", data_type="bigint"),
        foreign_join,
    ]
    with pytest.raises(IllegalArgumentException, match="不属于"):
        engine.generate(
            master,
            master_cols,
            sub_tables=[
                {
                    "table": valid_child,
                    "columns": foreign_child_cols,
                    "sub_join_column": foreign_join,
                }
            ],
        )

    # 4. sub_join_column 未标 table_id 但子表列清单里匹配列归属外表（table_id=999）同样拒绝
    untagged_join = _make_codegen_col(
        12, "order_id", table_id=None, field_type="int", data_type="bigint"
    )
    with pytest.raises(IllegalArgumentException, match="不属于"):
        engine.generate(
            master,
            master_cols,
            sub_tables=[
                {
                    "table": valid_child,
                    "columns": foreign_child_cols,
                    "sub_join_column": untagged_join,
                }
            ],
        )
