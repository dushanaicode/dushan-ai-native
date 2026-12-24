import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SwitchStatusValue } from '#/constants/status';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSimpleDictTypeList } from '#/api/system/dict/type';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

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
      component: 'Input',
      componentProps: {
        placeholder: $t('ui.formRules.required', [$t('page.system.dict.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.dict.name'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('ui.formRules.required', [$t('infraTools.dictType')]),
      },
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({ disabled: !!values.id }),
      },
      fieldName: 'type',
      label: $t('infraTools.dictType'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Textarea',
      componentProps: {
        maxlength: 500,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.remark'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'remark',
      label: $t('page.system.common.remark'),
      rules: z
        .string()
        .max(500, $t('page.system.common.remarkLimit'))
        .nullable()
        .optional(),
    },
  ];
}

export function useTypeGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('page.system.dict.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.dict.name'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('infraTools.dictType')]),
      },
      fieldName: 'type',
      label: $t('infraTools.dictType'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.member.user.statusPlaceholder'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.system.common.createTime'),
    },
  ];
}

export function useTypeGridColumns(
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: any,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.dict.id'),
    },
    {
      field: 'name',
      minWidth: 200,
      title: $t('page.system.dict.name'),
    },
    {
      field: 'type',
      minWidth: 220,
      title: $t('infraTools.dictType'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:dict:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'remark',
      minWidth: 180,
      title: $t('page.system.common.remark'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      minWidth: 120,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}

export function useDataFormSchema(): VbenFormSchema[] {
  // 与后端 DictDataRespVO.colorType 枚举值一致
  const colorOptions = [
    { label: $t('utils.notification.pushSummary.none'), value: '' },
    { label: $t('page.system.dict.primary'), value: 'primary' },
    { label: $t('page.system.dict.success'), value: 'success' },
    { label: $t('infraTools.websocket.logType.info'), value: 'info' },
    { label: $t('page.system.dict.warning'), value: 'warning' },
    { label: $t('page.system.dict.danger'), value: 'danger' },
    { label: $t('utils.fileBrowser.default'), value: 'default' },
  ];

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
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleDictTypeList,
        labelField: 'name',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('infraTools.dictType'),
        ]),
        valueField: 'type',
      },
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({ disabled: !!values.id }),
      },
      fieldName: 'dictType',
      label: $t('infraTools.dictType'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('ui.formRules.required', [
          $t('page.system.dict.dataLabel'),
        ]),
      },
      fieldName: 'label',
      label: $t('page.system.dict.dataLabel'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('ui.formRules.required', [
          $t('page.system.dict.dataValue'),
        ]),
      },
      fieldName: 'value',
      label: $t('page.system.dict.dataValue'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        placeholder: $t('ui.formRules.required', [
          $t('page.system.dict.order'),
        ]),
      },
      fieldName: 'sort',
      label: $t('page.system.dict.order'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: colorOptions,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.dict.color'),
        ]),
      },
      fieldName: 'colorType',
      label: $t('page.system.dict.color'),
    },
    {
      component: 'TagEditor',
      fieldName: 'tagStyle',
      help: $t('page.system.dict.styleHint'),
      label: $t('utils.tagEditor.title'),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.system.dict.permissionPlaceholder'),
      },
      fieldName: 'permission',
      help: $t('page.system.dict.permissionHint'),
      label: $t('page.system.common.permissionCode'),
    },
    {
      component: 'Textarea',
      componentProps: {
        maxlength: 500,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.remark'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'remark',
      label: $t('page.system.common.remark'),
      rules: z
        .string()
        .max(500, $t('page.system.common.remarkLimit'))
        .nullable()
        .optional(),
    },
  ];
}

export function useDataGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.dict.label'),
        ]),
      },
      fieldName: 'label',
      label: $t('page.system.dict.label'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.member.user.statusPlaceholder'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.system.common.createTime'),
    },
  ];
}

export function useDataGridColumns(
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: any,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.dict.code'),
    },
    {
      field: 'label',
      minWidth: 120,
      title: $t('page.system.dict.label'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:dict:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'colorType',
      minWidth: 120,
      slots: { default: 'colorType' },
      title: $t('page.system.dict.color'),
    },
    {
      cellRender: { name: 'CellTagStyle' },
      field: 'tagStyle',
      minWidth: 120,
      title: $t('utils.tagEditor.title'),
    },
    {
      field: 'value',
      minWidth: 100,
      title: $t('page.system.dict.value'),
    },
    {
      field: 'permission',
      minWidth: 180,
      title: $t('page.system.common.permissionCode'),
    },
    {
      field: 'sort',
      minWidth: 100,
      title: $t('page.system.dict.sort'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 120,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
