import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraConfigDataApi } from '#/api/infra/config/data';
import type { InfraConfigTypeApi } from '#/api/infra/config/type';

import { z } from '#/adapter/form';
import { getSimpleConfigTypeList } from '#/api/infra/config/type';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 配置类型新增/编辑表单 */
export function useTypeFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CONFIG_MODULE,
          'string',
        ),
        placeholder: $t('page.infra.config.selectOwnerModule'),
      }),
      fieldName: 'module',
      label: $t('page.infra.config.module'),
      rules: z.string().min(1, $t('page.infra.config.selectOwnerModule')),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.config.enterTypeName'),
      },
      fieldName: 'name',
      label: $t('page.infra.config.typeName'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.config.enterTypeCode'),
      },
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({ disabled: !!values.id }),
      },
      fieldName: 'code',
      label: $t('page.infra.config.typeCode'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.infra.common.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.common.enterRemark'),
      },
      fieldName: 'remark',
      label: $t('page.infra.common.remark'),
    },
  ];
}

/** 配置类型搜索表单 */
export function useTypeGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CONFIG_MODULE,
          'string',
        ),
        placeholder: $t('page.infra.config.selectModule'),
      }),
      fieldName: 'module',
      label: $t('page.infra.config.module'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.config.enterTypeName'),
      },
      fieldName: 'name',
      label: $t('page.infra.config.typeName'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.config.enterTypeCode'),
      },
      fieldName: 'code',
      label: $t('page.infra.config.typeCode'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.infra.common.selectStatus'),
      }),
      fieldName: 'status',
      label: $t('page.infra.common.status'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}

/** 配置类型表格列 */
export function useTypeGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: InfraConfigTypeApi.ConfigTypeRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<InfraConfigTypeApi.ConfigTypeRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.infra.config.typeId'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_CONFIG_MODULE },
      },
      field: 'module',
      minWidth: 110,
      title: $t('page.infra.config.module'),
    },
    {
      field: 'name',
      minWidth: 180,
      title: $t('page.infra.config.typeName'),
    },
    {
      field: 'code',
      minWidth: 200,
      title: $t('page.infra.config.typeCode'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['infra:config:type:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.infra.common.status'),
      width: 90,
    },
    {
      field: 'remark',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.common.remark'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.common.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 130,
    },
  ];
}

/** 配置数据新增/编辑表单 */
export function useDataFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'lockTypeId',
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleConfigTypeList,
        labelField: 'name',
        placeholder: $t('page.infra.config.selectType'),
        valueField: 'id',
      },
      dependencies: {
        triggerFields: ['id', 'lockTypeId'],
        resolve: ({ values }) => ({
          disabled: !!values.id || !!values.lockTypeId,
        }),
      },
      fieldName: 'typeId',
      label: $t('page.infra.config.type'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.config.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.config.name'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.config.enterKey'),
      },
      fieldName: 'key',
      label: $t('page.infra.config.key'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.config.enterValue'),
      },
      fieldName: 'value',
      label: $t('page.infra.config.value'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.config.enterDescription'),
      },
      fieldName: 'description',
      label: $t('page.infra.config.description'),
    },
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: [
          { label: $t('page.infra.config.textInput'), value: 'input' },
          { label: $t('page.infra.config.numberInput'), value: 'number' },
          { label: $t('page.infra.config.multiline'), value: 'textarea' },
          { label: $t('page.infra.config.switch'), value: 'switch' },
          { label: $t('page.infra.config.slider'), value: 'slider' },
          { label: $t('page.infra.config.dropdown'), value: 'select' },
        ],
        placeholder: $t('page.infra.config.selectControl'),
      },
      fieldName: 'inputType',
      label: $t('page.infra.config.control'),
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.config.enterProps', [
          '{"min":0,"max":100}',
        ]),
      },
      fieldName: 'inputProps',
      label: $t('page.infra.config.props'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('page.infra.config.enterOrder'),
      },
      defaultValue: 0,
      fieldName: 'sort',
      label: $t('page.infra.config.displayOrder'),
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
      defaultValue: true,
      fieldName: 'visible',
      label: $t('page.infra.config.visible'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.common.enterRemark'),
      },
      fieldName: 'remark',
      label: $t('page.infra.common.remark'),
    },
  ];
}

/** 配置数据搜索表单 */
export function useDataGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_CONFIG_MODULE,
          'string',
        ),
        placeholder: $t('page.infra.config.selectModule'),
      }),
      fieldName: 'module',
      label: $t('page.infra.config.module'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.config.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.config.name'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}

/** 配置数据表格列 */
export function useDataGridColumns(): VxeTableGridOptions<InfraConfigDataApi.ConfigDataRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.infra.config.configId'),
    },
    {
      field: 'typeName',
      minWidth: 160,
      title: $t('page.infra.config.type'),
    },
    {
      field: 'name',
      minWidth: 160,
      title: $t('page.infra.config.name'),
    },
    {
      field: 'key',
      minWidth: 180,
      title: $t('page.infra.config.key'),
    },
    {
      field: 'value',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.config.value'),
    },
    {
      field: 'description',
      minWidth: 200,
      showOverflow: 'tooltip',
      title: $t('page.infra.config.description'),
    },
    {
      field: 'inputType',
      minWidth: 110,
      title: $t('page.infra.config.control'),
    },
    {
      field: 'sort',
      minWidth: 80,
      title: $t('page.infra.config.order'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'visible',
      minWidth: 100,
      title: $t('page.infra.config.visible'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.common.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 130,
    },
  ];
}
