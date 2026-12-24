import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SwitchStatusValue } from '#/constants/status';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function usePostFormSchema(): VbenFormSchema[] {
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
        placeholder: $t('ui.formRules.required', [$t('page.system.post.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.post.name'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('ui.formRules.required', [$t('page.system.post.code')]),
      },
      fieldName: 'code',
      label: $t('page.system.post.code'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.displayOrder'),
        ]),
      },
      fieldName: 'sort',
      label: $t('page.system.common.displayOrder'),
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
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.remark'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'remark',
      label: $t('page.system.common.remark'),
    },
  ];
}

export function usePostGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('page.system.post.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.post.name'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('page.system.post.code')]),
      },
      fieldName: 'code',
      label: $t('page.system.post.code'),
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

export function usePostGridColumns(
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
      title: $t('page.system.post.id'),
    },
    {
      field: 'name',
      minWidth: 160,
      title: $t('page.system.post.name'),
    },
    {
      field: 'code',
      minWidth: 160,
      title: $t('page.system.post.code'),
    },
    {
      field: 'sort',
      minWidth: 100,
      title: $t('page.system.common.displayOrder'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:dept:post:update'], change: onStatusChange },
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
