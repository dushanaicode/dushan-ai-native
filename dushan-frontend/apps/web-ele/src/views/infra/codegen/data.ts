import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraCodegenApi } from '#/api/infra/codegen';
import type { SystemMenuApi } from '#/api/system/menu';

import { z } from '#/adapter/form';
import { getDataSourceConfigListByStatus } from '#/api/infra/data-source-config';
import { getMenuSimpleList } from '#/api/system/menu';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraCodegenTemplateTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

interface MenuTreeNode extends SystemMenuApi.MenuSimpleRespVO {
  children?: MenuTreeNode[];
  disabled?: boolean;
}

const pythonTypeOptions = [
  { label: 'int', value: 'int' },
  { label: 'str', value: 'str' },
  { label: 'float', value: 'float' },
  { label: 'Decimal', value: 'Decimal' },
  { label: 'bool', value: 'bool' },
  { label: 'date', value: 'date' },
  { label: 'time', value: 'time' },
  { label: 'datetime', value: 'datetime' },
  { label: 'bytes', value: 'bytes' },
];

const listConditionOptions = [
  { label: '=', value: '=' },
  { label: '!=', value: '!=' },
  { label: '>', value: '>' },
  { label: '>=', value: '>=' },
  { label: '<', value: '<' },
  { label: '<=', value: '<=' },
  { label: 'LIKE', value: 'LIKE' },
  { label: 'BETWEEN', value: 'BETWEEN' },
];

const subJoinExcludeFields = new Set([
  'create_time',
  'creator',
  'deleted',
  'id',
  'update_time',
  'updater',
]);

function buildMenuTree(list: SystemMenuApi.MenuSimpleRespVO[]): MenuTreeNode[] {
  const nodeMap = new Map<string, MenuTreeNode>();
  const roots: MenuTreeNode[] = [];

  for (const item of list) {
    nodeMap.set(item.id, {
      ...item,
      disabled: item.kind === 'action',
    });
  }

  for (const item of list) {
    const node = nodeMap.get(item.id);
    if (!node) continue;

    if (typeof item.parentId !== 'string' || item.parentId.length === 0) {
      throw new Error($t('infraTools.codegen.missingParentId', [item.id]));
    }
    const parentId = item.parentId;
    const parentNode = nodeMap.get(parentId);
    if (parentId !== '0' && parentNode) {
      parentNode.children ||= [];
      parentNode.children.push(node);
    } else {
      roots.push(node);
    }
  }

  return roots;
}

function columnOptions(columns: InfraCodegenApi.CodegenColumnRespVO[] = []) {
  return columns.map((column) => ({
    label: $t('infraTools.codegen.nameWithComment', [
      column.columnName,
      column.columnComment,
    ]),
    value: column.id,
  }));
}

function requiredString(message: string) {
  return z.string().min(1, message);
}

function requiredPatternString(
  message: string,
  pattern: RegExp,
  patternMessage: string,
) {
  return requiredString(message).regex(pattern, patternMessage);
}

/** 列表搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.codegen.enterTableName'),
      },
      fieldName: 'tableName',
      label: $t('infraTools.codegen.tableName'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.codegen.enterTableDescription'),
      },
      fieldName: 'tableComment',
      label: $t('infraTools.codegen.tableDescription'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('infraTools.codegen.createdAt'),
    },
  ];
}

/** 列表字段 */
export function useGridColumns(
  getDataSourceConfigName?: (dataSourceConfigId: string) => string | undefined,
): VxeTableGridOptions<InfraCodegenApi.CodegenTableRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'dataSourceConfigId',
      formatter: ({ cellValue }) => {
        if (typeof cellValue !== 'string' || cellValue.trim().length === 0) {
          throw new Error($t('infraTools.codegen.missingSourceId'));
        }
        return getDataSourceConfigName
          ? getDataSourceConfigName(cellValue) || '-'
          : cellValue;
      },
      minWidth: 140,
      title: $t('infraTools.codegen.dataSource'),
    },
    {
      field: 'tableName',
      fixed: 'left',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.codegen.tableName'),
    },
    {
      field: 'tableComment',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.codegen.tableDescription'),
    },
    {
      field: 'className',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.codegen.entity'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_CODEGEN_TEMPLATE_TYPE },
      },
      field: 'templateType',
      minWidth: 120,
      title: $t('infraTools.codegen.template'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('infraTools.codegen.createdAt'),
    },
    {
      field: 'updateTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('infraTools.codegen.updatedAt'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 300,
      slots: { default: 'actions' },
      title: $t('infraTools.codegen.actions'),
    },
  ];
}

/** 导入数据库表搜索表单 */
export function useImportTableFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'ApiSelect',
      componentProps: {
        api: () => getDataSourceConfigListByStatus(SwitchStatus.ENABLED),
        autoSelect: 'first',
        clearable: true,
        labelField: 'name',
        placeholder: $t('infraTools.codegen.selectSource'),
        valueField: 'id',
      },
      fieldName: 'dataSourceConfigId',
      label: $t('infraTools.codegen.dataSource'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.codegen.enterTableName'),
      },
      fieldName: 'tableName',
      label: $t('infraTools.codegen.tableName'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.codegen.enterTableDescription'),
      },
      fieldName: 'tableComment',
      label: $t('infraTools.codegen.tableDescription'),
    },
  ];
}

/** 导入数据库表字段 */
export function useImportTableColumns(): VxeTableGridOptions<InfraCodegenApi.DatabaseTableRespVO>['columns'] {
  return [
    { type: 'checkbox', width: 40 },
    {
      field: 'name',
      minWidth: 220,
      title: $t('infraTools.codegen.tableName'),
    },
    {
      field: 'comment',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('infraTools.codegen.tableDescription'),
    },
  ];
}

/** 基本信息表单 */
export function useBasicInfoFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterTableName'),
      },
      fieldName: 'tableName',
      label: $t('infraTools.codegen.tableName'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterTableDescription'),
      },
      fieldName: 'tableComment',
      label: $t('infraTools.codegen.tableDescription'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterClassName'),
      },
      fieldName: 'className',
      label: $t('infraTools.codegen.className'),
      rules: requiredPatternString(
        $t('infraTools.codegen.enterClassName'),
        /^[A-Z][A-Za-z0-9]*$/,
        $t('infraTools.codegen.invalidClassName'),
      ),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterAuthor'),
      },
      fieldName: 'author',
      label: $t('infraTools.codegen.author'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterRemark'),
        rows: 3,
      },
      fieldName: 'remark',
      formItemClass: 'col-span-2',
      label: $t('infraTools.codegen.remark'),
    },
  ];
}

/** 生成信息基础表单 */
export function useGenerationInfoBaseFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CODEGEN_TEMPLATE_TYPE,
          'number',
        ),
        placeholder: $t('infraTools.codegen.selectTemplate'),
      }),
      fieldName: 'templateType',
      label: $t('infraTools.codegen.generationTemplate'),
      rules: z.number().default(InfraCodegenTemplateTypeEnum.CRUD),
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CODEGEN_FRONT_TYPE,
          'number',
        ),
        placeholder: $t('infraTools.codegen.selectFrontend'),
      }),
      fieldName: 'frontType',
      label: $t('infraTools.codegen.frontend'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CODEGEN_SCENE,
          'number',
        ),
        placeholder: $t('infraTools.codegen.selectScene'),
      }),
      fieldName: 'scene',
      label: $t('infraTools.codegen.scene'),
      rules: 'selectRequired',
    },
    {
      component: 'ApiTreeSelect',
      componentProps: {
        api: async () => {
          const data = await getMenuSimpleList();
          return [
            {
              children: buildMenuTree(data),
              id: '0',
              kind: 'group',
              name: $t('infraTools.codegen.rootMenu'),
              parentId: '0',
            },
          ];
        },
        checkStrictly: true,
        childrenField: 'children',
        clearable: true,
        labelField: 'name',
        placeholder: $t('infraTools.codegen.selectParentMenu'),
        defaultExpandAll: true,
        valueField: 'id',
      },
      fieldName: 'parentMenuId',
      label: $t('infraTools.codegen.parentMenu'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.moduleExample'),
      },
      fieldName: 'moduleName',
      label: $t('infraTools.codegen.moduleName'),
      rules: requiredPatternString(
        $t('infraTools.codegen.enterModuleName'),
        /^[a-z][a-z0-9_]*$/,
        $t('infraTools.codegen.invalidModuleName'),
      ),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.businessExample'),
      },
      fieldName: 'businessName',
      label: $t('infraTools.codegen.businessName'),
      rules: requiredPatternString(
        $t('infraTools.codegen.enterBusinessName'),
        /^[a-z][a-z0-9_]*$/,
        $t('infraTools.codegen.invalidBusinessName'),
      ),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('infraTools.codegen.enterClassDescription'),
      },
      fieldName: 'classComment',
      label: $t('infraTools.codegen.classDescription'),
      rules: requiredString($t('infraTools.codegen.enterClassDescription')),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
      }),
      fieldName: 'enableExport',
      label: $t('infraTools.codegen.enableExport'),
      rules: z.boolean().default(true),
    },
  ];
}

/** 树表生成信息 */
export function useGenerationInfoTreeFormSchema(
  columns: InfraCodegenApi.CodegenColumnRespVO[] = [],
): VbenFormSchema[] {
  return [
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: columnOptions(columns),
        placeholder: $t('infraTools.codegen.selectParentId'),
      },
      fieldName: 'treeParentColumnId',
      label: $t('infraTools.codegen.parentIdField'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: columnOptions(columns),
        placeholder: $t('infraTools.codegen.selectNameField'),
      },
      fieldName: 'treeNameColumnId',
      label: $t('infraTools.labelField'),
      rules: 'selectRequired',
    },
  ];
}

/** 主子表生成信息 */
export function useGenerationInfoSubTableFormSchema(
  columns: InfraCodegenApi.CodegenColumnRespVO[] = [],
  tables: InfraCodegenApi.CodegenTableRespVO[] = [],
  currentTableId?: string,
): VbenFormSchema[] {
  const filteredTables = currentTableId
    ? tables.filter((table) => table.id !== currentTableId)
    : tables;
  const filteredColumns = columns.filter(
    (column) => !subJoinExcludeFields.has(column.columnName),
  );

  return [
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: filteredTables.map((table) => ({
          label: $t('infraTools.codegen.nameWithComment', [
            table.tableName,
            table.tableComment,
          ]),
          value: table.id,
        })),
        placeholder: $t('infraTools.codegen.selectMasterTable'),
      },
      fieldName: 'masterTableId',
      label: $t('infraTools.codegen.masterTable'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: columnOptions(filteredColumns),
        placeholder: $t('infraTools.codegen.selectJoinField'),
      },
      fieldName: 'subJoinColumnId',
      label: $t('infraTools.codegen.joinField'),
      rules: 'selectRequired',
    },
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: [
          { label: $t('infraTools.codegen.oneToMany'), value: true },
          { label: $t('infraTools.codegen.oneToOne'), value: false },
        ],
      },
      fieldName: 'subJoinMany',
      label: $t('infraTools.codegen.relationship'),
      rules: z.boolean().nullable().default(true),
    },
  ];
}

/** 字段配置表格 */
export function useCodegenColumnTableColumns(): VxeTableGridOptions<InfraCodegenApi.CodegenColumnRespVO>['columns'] {
  return [
    {
      field: 'columnName',
      fixed: 'left',
      minWidth: 140,
      title: $t('infraTools.codegen.columnName'),
    },
    {
      field: 'columnComment',
      minWidth: 140,
      slots: { default: 'columnComment' },
      title: $t('infraTools.codegen.columnDescription'),
    },
    {
      field: 'dataType',
      minWidth: 110,
      title: $t('infraTools.codegen.dataType'),
    },
    {
      field: 'fieldType',
      minWidth: 130,
      params: { options: pythonTypeOptions },
      slots: { default: 'fieldType' },
      title: $t('infraTools.codegen.pythonType'),
    },
    {
      field: 'fieldName',
      minWidth: 130,
      slots: { default: 'fieldName' },
      title: $t('infraTools.codegen.pythonField'),
    },
    {
      align: 'center',
      field: 'createOperation',
      slots: { default: 'createOperation' },
      title: $t('infraTools.codegen.insert'),
      width: 70,
    },
    {
      align: 'center',
      field: 'updateOperation',
      slots: { default: 'updateOperation' },
      title: $t('infraTools.codegen.edit'),
      width: 70,
    },
    {
      align: 'center',
      field: 'listOperationResult',
      slots: { default: 'listOperationResult' },
      title: $t('infraTools.codegen.list'),
      width: 70,
    },
    {
      align: 'center',
      field: 'listOperation',
      slots: { default: 'listOperation' },
      title: $t('infraTools.codegen.query'),
      width: 70,
    },
    {
      field: 'listOperationCondition',
      minWidth: 120,
      params: { options: listConditionOptions },
      slots: { default: 'listOperationCondition' },
      title: $t('infraTools.codegen.queryType'),
    },
    {
      align: 'center',
      field: 'nullable',
      slots: { default: 'nullable' },
      title: $t('infraTools.codegen.nullable'),
      width: 80,
    },
    {
      field: 'htmlType',
      minWidth: 140,
      params: {
        options: [
          { label: $t('infraTools.codegen.input'), value: 'input' },
          { label: $t('infraTools.codegen.textarea'), value: 'textarea' },
          { label: $t('infraTools.codegen.select'), value: 'select' },
          { label: $t('infraTools.codegen.radio'), value: 'radio' },
          { label: $t('infraTools.codegen.checkbox'), value: 'checkbox' },
          { label: $t('infraTools.codegen.datePicker'), value: 'datetime' },
          { label: $t('infraTools.image'), value: 'imageUpload' },
          { label: $t('infraTools.file'), value: 'fileUpload' },
          { label: $t('infraTools.codegen.richText'), value: 'editor' },
        ],
      },
      slots: { default: 'htmlType' },
      title: $t('infraTools.codegen.displayType'),
    },
    {
      field: 'dictType',
      minWidth: 160,
      slots: { default: 'dictType' },
      title: $t('infraTools.dictType'),
    },
    {
      field: 'example',
      minWidth: 140,
      slots: { default: 'example' },
      title: $t('infraTools.codegen.example'),
    },
  ];
}
