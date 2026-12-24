import ast
import os
import shutil
import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest

from module_infra.controller.admin.codegen.vo.codegen_table_resp_vo import CodegenTableRespVO
from module_infra.dal.dataobject.codegen.codegen_column_do import CodegenColumnDO
from module_infra.dal.dataobject.codegen.codegen_table_do import CodegenTableDO
from module_infra.util.codegen.codegen_builder_utils import CodegenBuilderUtils
from module_infra.util.codegen.codegen_engine_utils import CodegenEngineUtils

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("parent", [0, "0", None, 758589388660256768])
def test_codegen_parent_menu_response_keeps_root(parent):
    result = CodegenTableRespVO(
        id=1,
        data_source_config_id=2,
        table_name="qa_record",
        class_name="Record",
        parent_menu_id=parent,
    )
    assert result.parent_menu_id == (None if parent is None else str(parent))


def _generate_files(
    frontend, template, export, has_dictionary, *, join_many=True, name="RecordItem"
):
    module = f"qa{frontend}_{template}_{int(export)}_{int(has_dictionary)}"
    if not join_many:
        module += "_one"
    business = CodegenBuilderUtils.to_class_file_name(name)
    table = CodegenTableDO(
        id=1,
        table_name=f"{module}_{business}",
        module_name=module,
        business_name=business,
        class_name=name,
        table_comment="客户记录",
        class_comment='客户 "O\'Brien" <记录>',
        template_type=template,
        front_type=frontend,
        enable_export=export,
        tree_parent_column_id=4,
        tree_name_column_id=2,
        parent_menu_id=0,
    )

    def make_columns(target_table_id: int) -> list[CodegenColumnDO]:
        result: list[CodegenColumnDO] = []
        for index, (name, field_type, data_type) in enumerate(
            [
                ("id", "int", "bigint"),
                ("name", "str", "varchar"),
                ("status", "int", "tinyint"),
                ("parent_id", "int", "bigint"),
                ("amount", "Decimal", "decimal"),
                ("event_time", "datetime", "datetime"),
                ("event_date", "date", "date"),
                ("revision_note", "str", "varchar"),
                ("initial_value", "str", "varchar"),
            ],
            1,
        ):
            result.append(
                CodegenColumnDO(
                    type_metadata_synced=True,
                    id=index,
                    table_id=target_table_id,
                    column_name=name,
                    column_comment=f"{name} 的 '描述'\\路径\n\"time\"",
                    field_name=name,
                    field_type=field_type,
                    data_type=data_type,
                    nullable=name == "revision_note",
                    primary_key=name == "id",
                    create_operation=name not in {"id", "revision_note"},
                    update_operation=name not in {"id", "initial_value"},
                    list_operation=name in {"name", "status", "event_time"},
                    list_operation_condition="BETWEEN" if name == "event_time" and export else "=",
                    list_operation_result=True,
                    dict_type="common_status" if name == "status" and has_dictionary else None,
                    html_type="radio"
                    if name == "status"
                    else "datetime"
                    if name in {"event_date", "event_time"}
                    else "input",
                    computed_expression=None,
                    column_size=50,
                )
            )
        return result

    columns = make_columns(1)
    children = []
    if template == 15:
        child_names = ["child_item", "detail"] if join_many else ["child_item"]
        for table_id, child_name in enumerate(child_names, 2):
            child_columns = make_columns(table_id)
            child = CodegenTableDO(
                id=table_id,
                module_name=module,
                table_name=f"{module}_{child_name}",
                business_name=child_name,
                class_name=CodegenBuilderUtils.to_pascal_case(child_name),
                table_comment="子表",
                class_comment="子项" if child_name == "child_item" else "明细",
                master_table_id=1,
                sub_join_column_id=child_columns[3].id,
            )
            children.append(
                {
                    "table": child,
                    "columns": child_columns,
                    "sub_join_column": child_columns[3],
                    "sub_join_many": join_many,
                }
            )
    return module, CodegenEngineUtils().generate(table, columns, sub_tables=children)


@pytest.mark.parametrize("frontend", [0, 1])
@pytest.mark.parametrize("template", [1, 2, 15])
@pytest.mark.parametrize("export", [False, True])
@pytest.mark.parametrize("has_dictionary", [False, True])
def test_codegen_frontend_paths_and_rendered_contracts(
    frontend, template, export, has_dictionary, tmp_path
):
    module, files = _generate_files(frontend, template, export, has_dictionary)
    paths = {item["filePath"] for item in files}
    assert f"frontend/views/{module}/record-item/modules/form.vue" in paths
    assert f"frontend/api/{module}/record-item/index.ts" in paths
    query_kind = "list" if template == 2 else "page"
    other_query_kind = "page" if template == 2 else "list"
    vo_directory = f"module_{module}/controller/admin/record_item/vo"
    if template == 15:
        vo_directory += "/record_item"
        assert (
            f"module_{module}/controller/admin/record_item/vo/child_item/child_item_resp_vo.py"
            in paths
        )
    assert f"{vo_directory}/record_item_{query_kind}_req_vo.py" in paths
    assert f"{vo_directory}/record_item_{other_query_kind}_req_vo.py" not in paths
    index = next(
        item["code"] for item in files if item["filePath"].endswith("/record-item/index.vue")
    )
    assert 'template #actions="{ row }"' in index
    assert " as number" not in index
    assert "CellOperation" not in index
    schema = next(item["code"] for item in files if item["filePath"].endswith("/data.ts"))
    assert ("useDictionary" in schema) == has_dictionary
    form_schema = schema.split("export function useFormSchema")[1].split("\n}\n", 1)[0]
    assert "fieldName: 'revisionNote'" in form_schema
    assert "fieldName: 'initialValue'" in form_schema
    if template != 2:
        assert "page: page.currentPage" in index and "pageSize: page.pageSize" in index
        search_schema = schema.split("export function useGridFormSchema")[1].split("/** 表格列 */")[
            0
        ]
        assert ("component: 'RangePicker'" in search_schema) == export
    if template == 15:
        assert "GridApi.setGridOptions({ data })" in index

    target = tmp_path
    if directory := os.environ.get("DUSHAN_CODEGEN_ARTIFACTS"):
        target = Path(directory).resolve()
        assert target.is_relative_to((Path.cwd() / "Temp").resolve())
    for item in files:
        path = (target / item["filePath"]).resolve()
        assert path.is_relative_to(target.resolve())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(item["code"], encoding="utf-8", newline="\n")
        if path.suffix == ".py":
            tree = ast.parse(item["code"])
            classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
            assert len(classes) == 1, item["filePath"]
            assert CodegenBuilderUtils.to_class_file_name(classes[0].name) == path.stem


@pytest.mark.parametrize("value", ['客户 "姓名"', "O'Brien", "路径\\目录\n'金额' \"date\""])
def test_python_metadata_round_trips(value):
    literal = CodegenEngineUtils()._get_env().filters["pyrepr"](value)
    assert ast.literal_eval(literal) == value
    assert literal[0] == ("'" if value.count('"') > value.count("'") else '"')


@pytest.fixture(scope="module")
def style_output(tmp_path_factory):
    target = tmp_path_factory.mktemp("generated")
    variants = [
        (1, True, "RecordItem"),
        (2, True, "Node"),
        (15, False, "CourseBookingRecordDetail"),
        (15, True, "RecordItem"),
    ]
    for (template, many, name), export, dictionary in product(
        variants, [False, True], [False, True]
    ):
        _, files = _generate_files(0, template, export, dictionary, join_many=many, name=name)
        for item in files:
            path = target / item["filePath"]
            if path.suffix in {".py", ".vue", ".ts"}:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(item["code"], encoding="utf-8", newline="\n")
    return target


def test_generated_python_matches_project_ruff(style_output):
    assert len(list(style_output.glob("module_*"))) == 16
    config = ROOT / "dushan-backend/pyproject.toml"
    for command in (["check"], ["format", "--check"]):
        subprocess.run(
            [sys.executable, "-m", "ruff", *command, "--config", config, "."],
            cwd=style_output,
            check=True,
        )


def test_generated_controller_metadata(style_output):
    controllers = list(style_output.rglob("*_controller.py"))
    # 16 个主表，4 组单子表和 4 组双子表。
    assert len(controllers) == 16 + 4 + 8
    labels = {"child_item_controller.py": "子项", "detail_controller.py": "明细"}
    for path in controllers:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        router = next(node.value for node in tree.body if isinstance(node, ast.Assign))
        tags = next(kw.value for kw in router.keywords if kw.arg == "tags")
        label = labels[path.name] if path.name in labels else '客户 "O\'Brien" <记录>'
        assert ast.literal_eval(tags) == [label]
        summaries = []
        for method in (node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)):
            route = next(
                d
                for d in method.decorator_list
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
            )
            summary = ast.literal_eval(
                next(kw.value for kw in route.keywords if kw.arg == "summary")
            )
            assert label in summary and summary != label
            summaries.append(summary)
        assert summaries and len(summaries) == len(set(summaries))


def test_generated_element_plus_matches_project_style(style_output):
    frontend = ROOT / "dushan-frontend"
    if not shutil.which("node") or not all(
        (frontend / "node_modules" / tool).is_dir()
        for tool in ("eslint", "oxfmt", "@vben/eslint-config", "@vben/oxfmt-config")
    ):
        pytest.skip("未安装 Node.js 或管理端 ESLint、oxfmt 依赖")
    source_root = style_output / "frontend"
    # 在管理端真实目标路径匹配 ESLint 规则，生成物只写入临时目录。
    script = """
import { globSync, readFileSync } from 'node:fs';
import { join, sep } from 'node:path';
import { ESLint } from 'eslint';
import { format } from 'oxfmt';
import config from './oxfmt.config.ts';

const lint = new ESLint();
const cwd = process.argv[1];
const files = globSync('**/*.{ts,vue}', { cwd });
if (files.length !== 16 * 4) throw new Error('生成文件数量不符');
for (const path of files) {
  const filePath = 'apps/web-ele/src/' + path.split(sep).join('/');
  const source = readFileSync(join(cwd, path), 'utf8');
  const [result] = await lint.lintText(source, { filePath });
  const formatted = await format(filePath, source, config);
  if (result.messages.length || formatted.errors.length || formatted.code !== source) {
    console.error(path, result.messages.map(m => [m.line, m.message]), formatted.errors,
      formatted.code !== source ? 'oxfmt' : '');
    process.exitCode = 1;
  }
}
"""
    subprocess.run(
        ["node", "--input-type=module", "-e", script, source_root],
        cwd=frontend,
        check=True,
    )


@pytest.mark.parametrize("frontend", [0, 1], ids=["ele", "antd"])
def test_codegen_vue_templates_tree_parent_export_form_and_sub_race_runtime(frontend, tmp_path):
    """验证两套 Vue 模板：树表使用真实父列、导出缺组件报错、编辑锁 ID 禁转新增、主子切行作废旧响应。"""
    import re

    module = f"rt_vue_{frontend}"
    # 1. 树表：验证自定义父字段名 superior_id -> superiorId（不得回退 parentId），导出无 ?. 静默吞掉
    tree_table = CodegenTableDO(
        id=1,
        table_name=f"{module}_node",
        module_name=module,
        business_name="node",
        class_name="TreeNode",
        table_comment="节点",
        class_comment="节点",
        template_type=2,
        front_type=frontend,
        enable_export=True,
        tree_parent_column_id=3,
        tree_name_column_id=2,
        parent_menu_id=0,
    )
    tree_cols = [
        CodegenColumnDO(
            type_metadata_synced=True,
            id=1,
            table_id=1,
            column_name="id",
            field_name="id",
            column_comment="编号",
            field_type="int",
            data_type="bigint",
            primary_key=True,
            nullable=False,
            list_operation_result=True,
        ),
        CodegenColumnDO(
            type_metadata_synced=True,
            id=2,
            table_id=1,
            column_name="node_name",
            field_name="node_name",
            column_comment="名称",
            field_type="str",
            data_type="varchar",
            column_size=64,
            primary_key=False,
            nullable=False,
            list_operation_result=True,
        ),
        CodegenColumnDO(
            type_metadata_synced=True,
            id=3,
            table_id=1,
            column_name="superior_id",
            field_name="superior_id",
            column_comment="上级编号",
            field_type="int",
            data_type="bigint",
            primary_key=False,
            nullable=True,
            list_operation_result=True,
        ),
    ]
    tree_files = CodegenEngineUtils().generate(tree_table, tree_cols)
    tree_index = next(f["code"] for f in tree_files if f["filePath"].endswith("/index.vue"))
    assert "parentField: 'superiorId'" in tree_index
    assert "parentId" not in tree_index
    assert "exportTableRef.value?." not in tree_index

    # 2. 主子表：生成 form.vue 与 index.vue，并在 Node 运行时实测表单与主子列表竞态逻辑
    master_table = CodegenTableDO(
        id=10,
        table_name=f"{module}_order",
        module_name=module,
        business_name="order",
        class_name="SalesOrder",
        table_comment="销售订单",
        class_comment="销售订单",
        template_type=15,
        front_type=frontend,
        enable_export=True,
        parent_menu_id=0,
    )
    master_cols = [
        CodegenColumnDO(
            type_metadata_synced=True,
            id=1,
            table_id=10,
            column_name="id",
            field_name="id",
            column_comment="编号",
            field_type="int",
            data_type="bigint",
            primary_key=True,
            nullable=False,
            list_operation_result=True,
        ),
        CodegenColumnDO(
            type_metadata_synced=True,
            id=2,
            table_id=10,
            column_name="title",
            field_name="title",
            column_comment="标题",
            field_type="str",
            data_type="varchar",
            column_size=64,
            primary_key=False,
            nullable=False,
            list_operation_result=True,
        ),
    ]
    child_table = CodegenTableDO(
        id=11,
        table_name=f"{module}_order_line",
        module_name=module,
        business_name="order_line",
        class_name="OrderLine",
        table_comment="订单行",
        class_comment="订单行",
        master_table_id=10,
        sub_join_column_id=22,
    )
    join_col = CodegenColumnDO(
        type_metadata_synced=True,
        id=22,
        table_id=11,
        column_name="order_id",
        field_name="order_id",
        column_comment="订单编号",
        field_type="int",
        data_type="bigint",
        primary_key=False,
        nullable=False,
        list_operation_result=True,
    )
    child_cols = [
        CodegenColumnDO(
            type_metadata_synced=True,
            id=21,
            table_id=11,
            column_name="id",
            field_name="id",
            column_comment="编号",
            field_type="int",
            data_type="bigint",
            primary_key=True,
            nullable=False,
            list_operation_result=True,
        ),
        join_col,
        CodegenColumnDO(
            type_metadata_synced=True,
            id=23,
            table_id=11,
            column_name="sku",
            field_name="sku",
            column_comment="商品",
            field_type="str",
            data_type="varchar",
            column_size=64,
            primary_key=False,
            nullable=False,
            list_operation_result=True,
        ),
    ]
    sub_files = CodegenEngineUtils().generate(
        master_table,
        master_cols,
        sub_tables=[{"table": child_table, "columns": child_cols, "sub_join_column": join_col}],
    )
    form_vue = next(f["code"] for f in sub_files if f["filePath"].endswith("/modules/form.vue"))
    index_vue = next(f["code"] for f in sub_files if f["filePath"].endswith("/index.vue"))

    def extract_setup(vue_code: str) -> str:
        match = re.search(r"<script[^>]*>(.*?)</script>", vue_code, re.S)
        assert match is not None
        lines = match.group(1).splitlines()
        body_lines = []
        in_import = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("import "):
                in_import = " from " not in stripped
                continue
            if in_import:
                if " from " in stripped:
                    in_import = False
                continue
            body_lines.append(line)
        return "\n".join(body_lines)

    form_body = extract_setup(form_vue)
    index_body = extract_setup(index_vue)

    harness = tmp_path / f"verify_vue_{frontend}.ts"
    harness.write_text(
        f"""
import assert from 'node:assert/strict';

type WatchOptions = {{
  flush?: 'pre' | 'post' | 'sync';
}};

type Watcher = {{
  source: {{ value: any }};
  cb: (newVal: any, oldVal: any, onCleanup: (fn: () => void) => void) => void;
  flush: 'pre' | 'post' | 'sync';
  cleanup: (() => void) | null;
  queued: boolean;
  oldVal: any;
}};

function createVueRuntime() {{
  const watchers: Watcher[] = [];
  const unmountHooks: Array<() => void> = [];
  function runWatcher(w: Watcher, next: any, prev: any) {{
    if (w.cleanup) {{
      w.cleanup();
      w.cleanup = null;
    }}
    w.cb(next, prev, (fn) => {{ w.cleanup = fn; }});
  }}
  function ref<T>(initial?: T) {{
    let current = initial;
    const r = {{
      get value() {{ return current; }},
      set value(next: T) {{
        const prev = current;
        if (Object.is(prev, next)) return;
        current = next;
        for (const w of watchers) {{
          if (w.source !== r) continue;
          if (w.flush === 'sync') {{
            runWatcher(w, next, prev);
          }} else if (!w.queued) {{
            w.queued = true;
            w.oldVal = prev;
            queueMicrotask(() => {{
              w.queued = false;
              const latest = w.source.value;
              if (Object.is(latest, w.oldVal)) return;
              runWatcher(w, latest, w.oldVal);
            }});
          }}
        }}
      }},
    }};
    return r;
  }}
  function computed<T>(getter: () => T) {{
    return {{ get value() {{ return getter(); }} }};
  }}
  function watch(source: {{ value: any }}, cb: Watcher['cb'], options?: WatchOptions) {{
    const flush = options && options.flush ? options.flush : 'pre';
    watchers.push({{ source, cb, flush, cleanup: null, queued: false, oldVal: source.value }});
  }}
  function onUnmounted(fn: () => void) {{
    unmountHooks.push(fn);
  }}
  function unmount() {{
    for (const fn of unmountHooks) fn();
  }}
  return {{ ref, computed, watch, onUnmounted, unmount }};
}}

function deferred<T>() {{
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {{ resolve = res; reject = rej; }});
  return {{ promise, resolve, reject }};
}}

// ========== 1. 验证 form.vue：缺失详情/加载失败禁止提交、编辑仅更新原 ID、新建正常 ==========
{{
  const {{ ref, computed }} = createVueRuntime();
  const calls = {{ create: [] as any[], update: [] as any[], errors: [] as string[], state: {{ confirmDisabled: false }}, locked: false }};
  let modalData: any = null;
  let formValues: any = {{ title: '新标题' }};
  let getImpl: (id: string) => Promise<any> = async () => null;
  let modalHooks: any = null;
  const defineEmits = () => () => {{}};
  const $t = (key: string, args?: any[]) => `${{key}}:${{args ? args.join(',') : ''}}`;
  const ElMessage = {{ error: (m: string) => calls.errors.push(m), success: () => {{}} }};
  const message = {{ error: (m: string) => calls.errors.push(m), success: () => {{}}, loading: () => () => {{}} }};
  const useFormSchema = () => [];
  const useVbenForm = () => [null, {{
    validate: async () => ({{ valid: true }}),
    getValues: async () => ({{ ...formValues }}),
    setValues: async (v: any) => {{ formValues = {{ ...v }}; }},
  }}];
  const useVbenModal = (opts: any) => {{
    modalHooks = opts;
    return [null, {{
      getData: () => modalData,
      setState: (s: any) => Object.assign(calls.state, s),
      lock: () => {{ calls.locked = true; }},
      unlock: () => {{ calls.locked = false; }},
      close: async () => {{}},
    }}];
  }};
  const createSalesOrder = async (d: any) => {{ calls.create.push(d); }};
  const updateSalesOrder = async (d: any) => {{ calls.update.push(d); }};
  const getSalesOrder = async (id: string) => getImpl(id);

  {form_body}

  // (a) 正常新建
  modalData = {{}};
  await modalHooks.onOpenChange(true);
  assert.equal(calls.state.confirmDisabled, false);
  assert.ok(getTitle.value.includes('create'));
  await modalHooks.onConfirm();
  assert.equal(calls.create.length, 1);
  assert.equal(calls.update.length, 0);

  // (b) 详情返回空（记录已删）
  modalData = {{ id: '42' }};
  getImpl = async () => null;
  await modalHooks.onOpenChange(true);
  assert.equal(calls.state.confirmDisabled, true);
  assert.ok(getTitle.value.includes('edit'));
  await modalHooks.onConfirm();
  assert.equal(calls.create.length, 1);
  assert.equal(calls.update.length, 0);

  // (c) 详情请求抛错
  modalData = {{ id: '43' }};
  getImpl = async () => {{ throw new Error('network down'); }};
  await modalHooks.onOpenChange(true);
  assert.equal(calls.state.confirmDisabled, true);
  await modalHooks.onConfirm();
  assert.equal(calls.create.length, 1);
  assert.equal(calls.update.length, 0);

  // (d) 正常编辑且表单篡改/清空 id，仍只更新原目标 id='44'
  modalData = {{ id: '44' }};
  getImpl = async (id: string) => ({{ id, title: '原值' }});
  await modalHooks.onOpenChange(true);
  assert.equal(calls.state.confirmDisabled, false);
  assert.equal(calls.locked, false);
  formValues = {{ id: '', title: '改后值' }};
  await modalHooks.onConfirm();
  assert.equal(calls.create.length, 1);
  assert.equal(calls.update.length, 1);
  assert.equal(calls.update[0].id, '44');
  assert.equal(calls.update[0].title, '改后值');

  // (e) 详情加载途中关闭弹窗并重开新建，必须释放 modalApi.lock() 且晚到详情不污染新建态
  const pendingEdit1 = deferred<any>();
  modalData = {{ id: '45' }};
  getImpl = () => pendingEdit1.promise;
  const openEdit1 = modalHooks.onOpenChange(true);
  assert.equal(calls.locked, true);
  await modalHooks.onOpenChange(false);
  assert.equal(calls.locked, false);
  modalData = {{}};
  await modalHooks.onOpenChange(true);
  assert.equal(calls.locked, false);
  assert.equal(calls.state.confirmDisabled, false);
  pendingEdit1.resolve({{ id: '45', title: '晚到详情' }});
  await openEdit1;
  assert.equal(calls.locked, false);
  assert.equal(calls.state.confirmDisabled, false);
  formValues = {{ title: '新建记录' }};
  await modalHooks.onConfirm();
  assert.equal(calls.create.length, 2);
  assert.equal(calls.update.length, 1);

  // (f) 详情加载途中直接切回新建（未先 close），同样释放 modalApi.lock() 且旧请求失败不误报
  const pendingEdit2 = deferred<any>();
  const errorsBefore = calls.errors.length;
  modalData = {{ id: '46' }};
  getImpl = () => pendingEdit2.promise;
  const openEdit2 = modalHooks.onOpenChange(true);
  assert.equal(calls.locked, true);
  modalData = {{}};
  await modalHooks.onOpenChange(true);
  assert.equal(calls.locked, false);
  pendingEdit2.reject(new Error('stale failure'));
  await openEdit2;
  assert.equal(calls.locked, false);
  assert.equal(calls.errors.length, errorsBefore);
}}

// ========== 2. 验证 index.vue：主子逆序/切回原行/取消选中 + 导出缺组件与卸载 ==========
{{
  const {{ ref, watch, onUnmounted, unmount }} = createVueRuntime();
  const errors: string[] = [];
  const subGridHistory: any[] = [];
  const exportCalls: any[] = [];
  let fieldsDeferred = deferred<any[]>();
  const lineRequests: Array<{{ id: string; def: ReturnType<typeof deferred<any[]>> }}> = [];

  const $t = (key: string) => key;
  const isEmpty = (v: any[]) => v.length === 0;
  const useAccess = () => ({{ hasAccessByCodes: () => true }});
  const ACTION_ICON = {{ ADD: 'a', DOWNLOAD: 'd', DELETE: 'x', EDIT: 'e' }};
  const ElMessage = {{ error: (m: string) => errors.push(m), success: () => {{}} }};
  const ElLoading = {{ service: () => ({{ close: () => {{}} }}) }};
  const message = {{ error: (m: string) => errors.push(m), success: () => {{}}, loading: () => () => {{}} }};
  const Page = null;
  const Form = null;
  const TableAction = null;
  const VbenTableAction = null;
  const ElTabPane = null;
  const ElTabs = null;
  const Tabs = null;
  const useVbenModal = () => [null, {{ setData: () => ({{ open: () => {{}} }}) }}];
  const useExportModal = () => ({{ ExportModal: null }});
  const useGridColumns = () => [];
  const useGridFormSchema = () => [];
  const useSubOrderLineGridColumns = () => [];
  const useVbenVxeGrid = (cfg: any) => [null, {{
    query: () => {{}},
    formApi: {{ getValues: async () => ({{}}) }},
    setGridOptions: (opts: any) => {{ subGridHistory.push(opts.data); }},
  }}];
  const deleteSalesOrder = async () => {{}};
  const deleteSalesOrderList = async () => {{}};
  const getSalesOrderPage = async () => ({{ items: [], total: 0 }});
  const exportSalesOrder = async () => {{}};
  const getExportSalesOrderFields = async () => fieldsDeferred.promise;
  const getOrderLineListBySalesOrderId = (id: string) => {{
    const def = deferred<any[]>();
    lineRequests.push({{ id, def }});
    return def.promise;
  }};

  {index_body}

  // (a) 活跃页面缺导出组件时立刻报不可用
  exportTableRef.value = undefined;
  await handleExport();
  assert.equal(errors.length, 1);
  assert.ok(errors[0].includes('导出组件不可用'));

  // (b) 切行 A -> B，切行瞬间清空，B 先返回、A 晚返回不覆盖 B
  handleRowClick({{ row: {{ id: 'A' }} as any }});
  assert.equal(lineRequests.length, 1);
  handleRowClick({{ row: {{ id: 'B' }} as any }});
  assert.equal(lineRequests.length, 2);
  assert.deepEqual(subOrderLineList.value, []);
  lineRequests[1].def.resolve([{{ id: 'b1' }}]);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(subOrderLineList.value, [{{ id: 'b1' }}]);
  lineRequests[0].def.resolve([{{ id: 'a-stale' }}]);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(subOrderLineList.value, [{{ id: 'b1' }}]);

  // (c) 切回原行 A -> B -> A，先到的第二次 A 生效，晚到的旧 A1 作废
  handleRowClick({{ row: {{ id: 'A' }} as any }});
  const reqA1 = lineRequests[lineRequests.length - 1];
  handleRowClick({{ row: {{ id: 'B' }} as any }});
  handleRowClick({{ row: {{ id: 'A' }} as any }});
  const reqA2 = lineRequests[lineRequests.length - 1];
  assert.deepEqual(subOrderLineList.value, []);
  reqA2.def.resolve([{{ id: 'a-fresh' }}]);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(subOrderLineList.value, [{{ id: 'a-fresh' }}]);
  reqA1.def.resolve([{{ id: 'a-old-stale' }}]);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(subOrderLineList.value, [{{ id: 'a-fresh' }}]);

  // (d) 取消选中后，在途响应不得回填
  selectedRowId.value = null;
  assert.deepEqual(subOrderLineList.value, []);
  handleRowClick({{ row: {{ id: 'C' }} as any }});
  const reqC = lineRequests[lineRequests.length - 1];
  selectedRowId.value = null;
  reqC.def.resolve([{{ id: 'c-stale' }}]);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(subOrderLineList.value, []);

  // (e) 导出异步返回前页面已卸载：静默退出不报错也不调用导出组件
  exportTableRef.value = {{
    setData: (d: any) => exportCalls.push(['setData', d]),
    open: () => exportCalls.push(['open']),
  }};
  fieldsDeferred = deferred<any[]>();
  const exportTask = handleExport();
  unmount();
  fieldsDeferred.resolve([]);
  await exportTask;
  assert.equal(exportCalls.length, 0);
  assert.equal(errors.length, 1);
}}
console.log('VUE_TEMPLATE_RUNTIME_OK');
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", "--experimental-strip-types", str(harness)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "VUE_TEMPLATE_RUNTIME_OK" in proc.stdout
