from __future__ import annotations

import ast
import io
import json
import os
import re
import sys
import zipfile
from typing import Any

from jinja2 import Environment, FileSystemLoader
from loguru import logger

from framework.common.exception import IllegalArgumentException
from framework.starter_di.public import (
    util,
)
from module_infra.dal.dataobject.codegen.codegen_column_do import CodegenColumnDO
from module_infra.dal.dataobject.codegen.codegen_table_do import CodegenTableDO
from module_infra.definitions.enums.codegen.codegen_front_type_enum import CodegenFrontTypeEnum
from module_infra.definitions.enums.codegen.codegen_template_type_enum import (
    CodegenTemplateTypeEnum,
)
from module_infra.util.codegen.codegen_builder_utils import CodegenBuilderUtils
from module_infra.util.codegen.codegen_type_utils import CodegenTypeUtils

_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")
_BACKEND_TEMPLATES = [
    "python/do.py.jinja2",
    "python/mapper.py.jinja2",
    "python/service.py.jinja2",
    "python/service_impl.py.jinja2",
    "python/controller.py.jinja2",
    "python/vo/save_req_vo.py.jinja2",
    "python/vo/resp_vo.py.jinja2",
]
_SUB_TABLE_TEMPLATES = [
    "python_sub/do.py.jinja2",
    "python_sub/mapper.py.jinja2",
    "python_sub/controller.py.jinja2",
    "python_sub/resp_vo.py.jinja2",
]
_FRONTEND_COMMON_TEMPLATES = ["vue/api/index.ts.jinja2", "vue/views/data.ts.jinja2"]
_FRONTEND_ELE_TEMPLATES = ["vue_ele/views/index.vue.jinja2", "vue_ele/views/form.vue.jinja2"]
_FRONTEND_ANTD_TEMPLATES = ["vue_antd/views/index.vue.jinja2", "vue_antd/views/form.vue.jinja2"]
_SQL_TEMPLATES = ["sql/table.sql.jinja2", "sql/menu.sql.jinja2"]
_SYSTEM_RESERVED_FIELDS = frozenset(
    {"id", "creator", "create_time", "updater", "update_time", "deleted"}
)


@util()
class CodegenEngineUtils:
    """基于 Jinja2 的代码生成引擎

    当前实现使用固定的 Jinja2 模板生成代码骨架。
    """

    def __init__(self):
        self._env: Environment | None = None

    def _get_env(self) -> Environment:
        """懒加载 Jinja2 环境"""
        if self._env is None:
            self._env = Environment(
                loader=FileSystemLoader(_TEMPLATE_DIR),
                keep_trailing_newline=True,
                trim_blocks=True,
                lstrip_blocks=True,
            )
            self._env.policies["json.dumps_kwargs"] = {"ensure_ascii": False, "sort_keys": True}
            self._env.filters["js_import"] = self.javascript_import
            self._env.filters["jsrepr"] = self.javascript_string
            self._env.filters["pyrepr"] = self.python_string
            self._env.filters["storage_type"] = self.storage_type
            self._env.filters["computed_type"] = self.computed_type
            self._env.filters["sql_type"] = CodegenTypeUtils.sql_expression
            self._env.filters["request_type"] = self.request_type
            self._env.filters["response_type"] = self.response_type
            self._env.filters["camel_case"] = CodegenBuilderUtils.to_camel_case
            self._env.filters["pascal_case"] = CodegenBuilderUtils.to_pascal_case
        return self._env

    @staticmethod
    def python_string(value: str) -> str:
        """优先双引号，内嵌双引号更多时改用单引号以减少转义。"""
        literal = json.dumps(value, ensure_ascii=False)
        if value.count('"') > value.count("'"):
            return "'" + literal[1:-1].replace('\\"', '"').replace("'", "\\'") + "'"
        return literal

    def _render(self, template_path: str, context: dict[str, Any]) -> str:
        code = self._get_env().get_template(template_path).render(**context)
        if not template_path.endswith(".py.jinja2"):
            return code

        # 模板头部只声明候选导入。按正文的名称引用筛选，避免把字段名、注释算作使用。
        tree = ast.parse(code)
        used = {
            n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        }
        imports: dict[str, set[str]] = {}
        candidates = [node for node in tree.body if isinstance(node, ast.ImportFrom)]
        for node in candidates:
            for alias in node.names:
                if node.module == "__future__" or alias.name in used:
                    imports.setdefault(node.module, set()).add(alias.name)

        groups: list[list[str]] = [[], [], [], []]
        for module, names in sorted(imports.items()):
            root = module.split(".")[0]
            if root == "__future__":
                group = 0
            elif root in sys.stdlib_module_names:
                group = 1
            elif root == "framework" or root.startswith("module_"):
                group = 3
            else:
                group = 2
            ordered = sorted(names, key=lambda n: (not n.isupper(), not n[0].isupper(), n.lower()))
            prefix = f"from {module} import "
            line = prefix + ", ".join(ordered)
            if len(line) > 100:
                line = prefix + "(\n" + "".join(f"    {name},\n" for name in ordered) + ")"
            groups[group].append(line)
        header = "\n\n".join("\n".join(group) for group in groups if group)
        body = code.split("\n", candidates[-1].end_lineno)[-1].strip()
        separator = "\n\n" if template_path.endswith("/controller.py.jinja2") else "\n\n\n"
        return header + separator + body + "\n"

    @staticmethod
    def javascript_import(names: list[str], source: str) -> str:
        names = sorted(names, key=str.lower)
        line = f"import {{ {', '.join(names)} }} from '{source}';"
        if len(line) <= 80:
            return line
        return "import {\n" + "".join(f"  {name},\n" for name in names) + f"}} from '{source}';"

    def javascript_string(self, value: str) -> str:
        """按前端单引号风格生成字符串，并保留 script 标签边界的安全转义。"""
        literal = json.dumps(value, **self._get_env().policies["json.dumps_kwargs"])
        literal = literal.replace("<", "\\u003C").replace(">", "\\u003E").replace("&", "\\u0026")
        literal = re.sub(
            r"\\(?:u[0-9a-fA-F]{4}|.)",
            lambda match: "\\u" + match[0][2:].upper() if match[0].startswith("\\u") else match[0],
            literal,
        )
        if value.count("'") <= value.count('"'):
            literal = "'" + literal[1:-1].replace('\\"', '"').replace("'", "\\'") + "'"
        return literal

    def generate(
        self,
        table: CodegenTableDO,
        columns: list[CodegenColumnDO],
        sub_tables: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, str]]:
        """生成所有代码文件

        Args:
            table: 主表 DO
            columns: 主表列列表
            sub_tables: 子表信息列表（主子表模板专用）

        Returns:
            List[dict], 每个 dict 包含 'filePath' 和 'code'
        """
        context = self._build_context(table, columns, sub_tables)
        template_files = self._get_template_files(table.template_type, table.front_type)
        if table.enable_export and not context["is_tree"]:
            template_files.append("python/vo/export_req_vo.py.jinja2")
        files = []
        for tmpl_path in template_files:
            code = self._render(tmpl_path, context)
            output_path = self._build_output_path(tmpl_path, table, context["vo_package"])
            files.append({"filePath": output_path, "code": code})
        if context["sub_tables"]:
            for sub_info in context["sub_tables"]:
                sub_context = self._build_sub_table_context(table, sub_info)
                for tmpl_path in _SUB_TABLE_TEMPLATES:
                    code = self._render(tmpl_path, sub_context)
                    output_path = self._build_sub_output_path(tmpl_path, table, sub_info["table"])
                    files.append({"filePath": output_path, "code": code})
        return files

    def generate_zip(
        self,
        table: CodegenTableDO,
        columns: list[CodegenColumnDO],
        sub_tables: list[dict[str, Any]] | None = None,
    ) -> bytes:
        """生成代码并打包为 zip"""
        files = self.generate(table, columns, sub_tables=sub_tables)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in files:
                zf.writestr(file["filePath"], file["code"])
        return buffer.getvalue()

    def _build_context(
        self,
        table: CodegenTableDO,
        columns: list[CodegenColumnDO],
        sub_tables: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """构建模板上下文"""
        self._validate_identifiers(table, columns)
        primary_columns = [c for c in columns if c.primary_key]
        normal_columns = [c for c in columns if not c.primary_key]
        logger.debug(
            f"【CodegenEngineUtils】构建上下文: table={table.table_name}, 总列数={len(columns)}, 主键列={len(primary_columns)}, 普通列={len(normal_columns)}"
        )
        for c in columns:
            logger.debug(
                f"【CodegenEngineUtils】列: {c.column_name}, primary_key={c.primary_key}, field_name={c.field_name}, field_type={c.field_type}"
            )
        writable_columns = [
            c
            for c in columns
            if (c.create_operation or c.update_operation)
            and not c.primary_key
            and c.computed_expression is None
            and c.field_name not in {"creator", "create_time", "updater", "update_time", "deleted"}
        ]
        list_columns = [c for c in columns if c.list_operation]
        list_result_columns = [c for c in columns if c.list_operation_result]
        export_dict_columns = [
            c
            for c in list_result_columns
            if c.dict_type
            and c.field_name
            not in {
                "id",
                "creator",
                "create_time",
                "updater",
                "update_time",
                "deleted",
            }
        ]
        is_tree = table.template_type == CodegenTemplateTypeEnum.TREE.value
        is_sub = table.template_type == CodegenTemplateTypeEnum.SUB.value
        tree_parent_column = None
        tree_name_column = None
        if is_tree:
            tree_parent_column, tree_name_column = self._resolve_tree_columns(
                table, columns, primary_columns[0]
            )
        normalized_sub_tables = (
            self._validate_and_normalize_sub_tables(table, primary_columns[0], sub_tables)
            if is_sub or sub_tables
            else []
        )
        return {
            "table": table,
            "columns": columns,
            "primary_columns": primary_columns,
            "normal_columns": normal_columns,
            "writable_columns": writable_columns,
            "create_fields": ["id"]
            + [c.field_name for c in writable_columns if c.create_operation],
            "update_fields": ["id"]
            + [c.field_name for c in writable_columns if c.update_operation],
            "list_columns": list_columns,
            "list_result_columns": list_result_columns,
            "enable_export": table.enable_export,
            "export_dict_columns": export_dict_columns,
            "vo_package": self._vo_package(table, table, multiple=bool(normalized_sub_tables)),
            "module_name": table.module_name,
            "business_name": table.business_name,
            "class_name": table.class_name,
            "class_file_name": CodegenBuilderUtils.to_class_file_name(table.class_name),
            "class_comment": table.class_comment or table.table_comment,
            "table_name": table.table_name,
            "author": table.author,
            "package_name": f"module_{table.module_name}",
            "template_type": table.template_type,
            "is_tree": is_tree,
            "is_sub": is_sub,
            "tree_parent_column": tree_parent_column,
            "tree_name_column": tree_name_column,
            "sub_tables": normalized_sub_tables,
        }

    @staticmethod
    def _resolve_tree_columns(
        table: CodegenTableDO,
        columns: list[CodegenColumnDO],
        primary_column: CodegenColumnDO,
    ) -> tuple[CodegenColumnDO, CodegenColumnDO]:
        """校验树表父字段与名称字段的存在性、表归属、类型与列表响应可见性。"""
        if table.tree_parent_column_id is None or table.tree_name_column_id is None:
            raise IllegalArgumentException(
                msg="树表模板必须配置父编号字段和树名称字段",
                message_key="infra.codegen.tree_columns",
            )
        parent_matches = [c for c in columns if c.id == table.tree_parent_column_id]
        if len(parent_matches) != 1:
            raise IllegalArgumentException(
                msg="树表父编号字段不存在或配置不唯一", message_key="infra.codegen.parent_missing"
            )
        parent_col = parent_matches[0]
        if (
            table.id is not None
            and parent_col.table_id is not None
            and parent_col.table_id != table.id
        ):
            raise IllegalArgumentException(
                msg="树表父编号字段不属于当前表", message_key="infra.codegen.parent_table"
            )
        if parent_col.primary_key or parent_col.field_name in _SYSTEM_RESERVED_FIELDS:
            raise IllegalArgumentException(
                msg="树表父编号字段不能为主键或系统审计字段",
                message_key="infra.codegen.parent_reserved",
            )
        if parent_col.field_type != primary_column.field_type:
            raise IllegalArgumentException(
                msg="树表父编号字段类型必须与主键类型一致", message_key="infra.codegen.parent_type"
            )
        if parent_col.list_operation_result is not True:
            raise IllegalArgumentException(
                msg="树表父编号字段必须在列表响应中可见", message_key="infra.codegen.parent_hidden"
            )

        name_matches = [c for c in columns if c.id == table.tree_name_column_id]
        if len(name_matches) != 1:
            raise IllegalArgumentException(
                msg="树表名称字段不存在或配置不唯一", message_key="infra.codegen.node_missing"
            )
        name_col = name_matches[0]
        if table.id is not None and name_col.table_id is not None and name_col.table_id != table.id:
            raise IllegalArgumentException(
                msg="树表名称字段不属于当前表", message_key="infra.codegen.node_table"
            )
        if name_col.id == parent_col.id:
            raise IllegalArgumentException(
                msg="树表名称字段不能与父编号字段相同", message_key="infra.codegen.node_conflict"
            )
        if name_col.primary_key or name_col.field_name in _SYSTEM_RESERVED_FIELDS:
            raise IllegalArgumentException(
                msg="树表名称字段不能为主键或系统审计字段",
                message_key="infra.codegen.node_reserved",
            )
        if name_col.list_operation_result is not True:
            raise IllegalArgumentException(
                msg="树表名称字段必须在列表响应中可见", message_key="infra.codegen.node_hidden"
            )
        return parent_col, name_col

    def _validate_and_normalize_sub_tables(
        self,
        master_table: CodegenTableDO,
        master_primary_column: CodegenColumnDO,
        sub_tables: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """校验主子表关联元数据与子表描述完整性，拒绝残缺关联进入模板渲染。"""
        if not sub_tables:
            raise IllegalArgumentException(
                msg="主子表模板至少需要配置一张子表", message_key="infra.codegen.child_required"
            )
        normalized: list[dict[str, Any]] = []
        for sub_info in sub_tables:
            if not isinstance(sub_info, dict):
                raise IllegalArgumentException(msg="子表关联元数据格式无效")
            for required_key in ("table", "columns", "sub_join_column"):
                if required_key not in sub_info:
                    raise IllegalArgumentException(msg=f"子表关联元数据缺少必有键：{required_key}")
            sub_table = sub_info["table"]
            sub_columns = sub_info["columns"]
            sub_join_column = sub_info["sub_join_column"]
            if not isinstance(sub_table, CodegenTableDO) or not sub_columns:
                raise IllegalArgumentException(msg="子表定义或字段列表不能为空")
            self._validate_identifiers(sub_table, sub_columns)
            if (
                master_table.id is not None
                and sub_table.master_table_id is not None
                and sub_table.master_table_id != master_table.id
            ):
                raise IllegalArgumentException(
                    msg="子表 {} 未绑定当前主表",
                    message_key="infra.codegen.child_unlinked",
                    format_args=(sub_table.table_name,),
                )
            if not isinstance(sub_join_column, CodegenColumnDO):
                raise IllegalArgumentException(
                    msg=f"子表 {sub_table.table_name} 缺少合法的主子关联字段"
                )
            if (
                sub_table.sub_join_column_id is not None
                and sub_join_column.id != sub_table.sub_join_column_id
            ):
                raise IllegalArgumentException(
                    msg=f"子表 {sub_table.table_name} 关联字段与表定义不一致"
                )
            if (
                sub_table.id is not None
                and sub_join_column.table_id is not None
                and sub_join_column.table_id != sub_table.id
            ):
                raise IllegalArgumentException(
                    msg=f"子表 {sub_table.table_name} 的关联字段不属于该子表"
                )
            matched_join = [
                c
                for c in sub_columns
                if c.id == sub_join_column.id and c.field_name == sub_join_column.field_name
            ]
            if len(matched_join) != 1:
                raise IllegalArgumentException(
                    msg=f"子表 {sub_table.table_name} 的关联字段不存在于子表字段列表中"
                )
            matched_column = matched_join[0]
            if (
                sub_table.id is not None
                and matched_column.table_id is not None
                and matched_column.table_id != sub_table.id
            ):
                raise IllegalArgumentException(
                    msg=f"子表 {sub_table.table_name} 的关联字段不属于该子表"
                )
            if sub_join_column.primary_key or sub_join_column.field_name in _SYSTEM_RESERVED_FIELDS:
                raise IllegalArgumentException(
                    msg="子表 {} 的关联字段不能为主键或系统审计字段",
                    message_key="infra.codegen.join_reserved",
                    format_args=(sub_table.table_name,),
                )
            if sub_join_column.field_type != master_primary_column.field_type:
                raise IllegalArgumentException(
                    msg="子表 {} 的关联字段类型必须与主表主键一致",
                    message_key="infra.codegen.join_type",
                    format_args=(sub_table.table_name,),
                )
            raw_class_comment = (
                sub_table.class_comment.strip() if isinstance(sub_table.class_comment, str) else ""
            )
            raw_table_comment = (
                sub_table.table_comment.strip() if isinstance(sub_table.table_comment, str) else ""
            )
            sub_comment = raw_class_comment if raw_class_comment else raw_table_comment
            if not sub_comment:
                raise IllegalArgumentException(
                    msg="子表 {} 缺少类描述或表描述",
                    message_key="infra.codegen.child_description",
                    format_args=(sub_table.table_name,),
                )
            normalized.append(
                {
                    **sub_info,
                    "class_comment": sub_comment,
                    "class_file_name": CodegenBuilderUtils.to_class_file_name(sub_table.class_name),
                }
            )
        return normalized

    def _build_sub_table_context(
        self, master_table: CodegenTableDO, sub_info: dict[str, Any]
    ) -> dict[str, Any]:
        """构建子表模板上下文"""
        sub_table = sub_info["table"]
        sub_columns = sub_info["columns"]
        sub_join_column = sub_info["sub_join_column"]
        sub_comment = sub_info["class_comment"]
        sub_normal_columns = [
            c
            for c in sub_columns
            if not c.primary_key
            and c.field_name not in ["creator", "create_time", "updater", "update_time", "deleted"]
        ]
        sub_join_comment = (
            sub_join_column.column_comment
            if sub_join_column.column_comment
            else sub_join_column.field_name
        )
        return {
            "master_table": master_table,
            "master_module_name": master_table.module_name,
            "master_business_name": master_table.business_name,
            "master_class_name": master_table.class_name,
            "master_class_file_name": CodegenBuilderUtils.to_class_file_name(
                master_table.class_name
            ),
            "master_package_name": f"module_{master_table.module_name}",
            "vo_package": self._vo_package(master_table, sub_table, multiple=True),
            "table": sub_table,
            "columns": sub_columns,
            "normal_columns": sub_normal_columns,
            "sub_join_column": sub_join_column,
            "sub_join_field_name": sub_join_column.field_name,
            "sub_join_comment": sub_join_comment,
            "module_name": sub_table.module_name,
            "business_name": sub_table.business_name,
            "class_name": sub_table.class_name,
            "class_file_name": CodegenBuilderUtils.to_class_file_name(sub_table.class_name),
            "class_comment": sub_comment,
            "table_name": sub_table.table_name,
            "package_name": f"module_{sub_table.module_name}",
        }

    def _get_template_files(self, template_type: int, front_type: int = 0) -> list[str]:
        """根据模板类型和前端类型返回要渲染的模板文件列表"""
        templates = []
        templates.extend(_BACKEND_TEMPLATES)
        if template_type == CodegenTemplateTypeEnum.TREE.value:
            templates.append("python/vo/list_req_vo.py.jinja2")
        else:
            templates.append("python/vo/page_req_vo.py.jinja2")
        templates.extend(_FRONTEND_COMMON_TEMPLATES)
        if front_type == CodegenFrontTypeEnum.VUE3_VBEN5_ANTD.value:
            templates.extend(_FRONTEND_ANTD_TEMPLATES)
        else:
            templates.extend(_FRONTEND_ELE_TEMPLATES)
        templates.extend(_SQL_TEMPLATES)
        return templates

    @staticmethod
    def _vo_package(domain_table: CodegenTableDO, table: CodegenTableDO, *, multiple: bool) -> str:
        """按业务域的 Controller 数量确定 VO 包，资源名保留下划线。"""
        package = (
            f"module_{domain_table.module_name}.controller.admin.{domain_table.business_name}.vo"
        )
        if multiple:
            resource = CodegenBuilderUtils.to_class_file_name(table.class_name).removeprefix(
                f"{domain_table.business_name}_"
            )
            package += f".{resource}"
        return package

    def _build_output_path(self, tmpl_path: str, table: CodegenTableDO, vo_package: str) -> str:
        """构建输出文件路径"""
        module_name = table.module_name
        business_name = table.business_name
        class_file_name = CodegenBuilderUtils.to_class_file_name(table.class_name)
        output = tmpl_path.replace(".jinja2", "")
        if output.startswith("python/"):
            sub = output.replace("python/", "", 1)
            if sub.startswith("vo/"):
                vo_file = sub.replace("vo/", "")
                return f"{vo_package.replace('.', '/')}/{class_file_name}_{vo_file}"
            elif sub == "do.py":
                return (
                    f"module_{module_name}/dal/dataobject/{business_name}/{class_file_name}_do.py"
                )
            elif sub == "mapper.py":
                return (
                    f"module_{module_name}/dal/mapper/{business_name}/{class_file_name}_mapper.py"
                )
            elif sub == "service.py":
                return f"module_{module_name}/service/{business_name}/{class_file_name}_service.py"
            elif sub == "service_impl.py":
                return f"module_{module_name}/service/{business_name}/{class_file_name}_service_impl.py"
            elif sub == "controller.py":
                return f"module_{module_name}/controller/admin/{business_name}/{class_file_name}_controller.py"
            else:
                return f"module_{module_name}/{sub}"
        for prefix in ("vue_ele/", "vue_antd/", "vue/"):
            if output.startswith(prefix):
                sub = output.replace(prefix, "", 1)
                directory = business_name.replace("_", "-")
                if sub.startswith("api/"):
                    return f"frontend/api/{module_name}/{directory}/{sub.replace('api/', '')}"
                elif sub.startswith("views/"):
                    view = sub.removeprefix("views/")
                    if view == "form.vue":
                        view = "modules/form.vue"
                    return f"frontend/views/{module_name}/{directory}/{view}"
                else:
                    return f"frontend/{sub}"
        if output.startswith("sql/"):
            return f"sql/{business_name}_{output.replace('sql/', '')}"
        return output

    def _build_sub_output_path(
        self, tmpl_path: str, master_table: CodegenTableDO, sub_table: CodegenTableDO
    ) -> str:
        """构建子表输出文件路径"""
        module_name = sub_table.module_name
        business_name = sub_table.business_name
        class_file_name = CodegenBuilderUtils.to_class_file_name(sub_table.class_name)
        output = tmpl_path.replace(".jinja2", "")
        if output.startswith("python_sub/"):
            sub = output.replace("python_sub/", "", 1)
            if sub == "do.py":
                return (
                    f"module_{module_name}/dal/dataobject/{business_name}/{class_file_name}_do.py"
                )
            elif sub == "mapper.py":
                return (
                    f"module_{module_name}/dal/mapper/{business_name}/{class_file_name}_mapper.py"
                )
            elif sub == "controller.py":
                return f"module_{master_table.module_name}/controller/admin/{master_table.business_name}/{class_file_name}_controller.py"
            elif sub == "resp_vo.py":
                vo_package = self._vo_package(master_table, sub_table, multiple=True)
                return f"{vo_package.replace('.', '/')}/{class_file_name}_resp_vo.py"
        return output

    @staticmethod
    def _validate_identifiers(table, columns):
        """校验生成标识符、主键及已同步的物理类型合同。"""
        import keyword

        names = (
            table.module_name,
            table.business_name,
            table.class_name,
            *(column.field_name for column in columns),
        )
        if any((not name.isidentifier() or keyword.iskeyword(name) for name in names)):
            raise IllegalArgumentException(
                msg="生成的模块、业务、类和字段名称必须是 Python 标识符",
                message_key="infra.codegen.identifiers",
            )
        if [column.field_name for column in columns if column.primary_key] != ["id"]:
            raise IllegalArgumentException(
                msg="Native 代码模板要求单一 id 主键", message_key="infra.codegen.primary_key"
            )
        if any(column.type_metadata_synced is not True for column in columns):
            raise IllegalArgumentException(
                msg="物理类型元数据不完整，请先从数据库同步表结构",
                message_key="infra.codegen.sync_metadata",
            )

    @staticmethod
    def request_type(column):
        if column.field_name == "parent_id":
            return "SnowflakeReferenceInput"
        if column.field_name.endswith("_id") and column.field_type == "int":
            return "SnowflakeIdInput"
        return {
            "int": "int",
            "str": "str",
            "bool": "bool",
            "date": "date",
            "datetime": "datetime",
            "time": "time",
            "json": "dict",
            "float": "float",
            "Decimal": "Decimal",
            "bytes": "bytes",
        }[column.field_type]

    @staticmethod
    def response_type(column):
        value = CodegenEngineUtils.request_type(column)
        return {
            "SnowflakeIdInput": "SnowflakeIdStr",
            "SnowflakeReferenceInput": "SnowflakeCursorStr",
        }.get(value, value)

    @staticmethod
    def storage_type(column):
        return "dict" if column.field_type == "json" else column.field_type

    @staticmethod
    def computed_type(column):
        """按保存的物理类型生成字段声明。"""
        return CodegenTypeUtils.python_expression(column)
