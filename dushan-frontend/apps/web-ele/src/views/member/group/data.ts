import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberGroupApi } from '#/api/member/group';
import type { SwitchStatusValue } from '#/constants/status';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function useFormSchema(): VbenFormSchema[] {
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
        clearable: true,
        maxlength: 64,
        placeholder: $t('page.member.group.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.group.name'),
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
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.member.common.remarkPlaceholder'),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'remark',
      label: $t('page.member.common.remark'),
    },
  ];
}

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.group.namePlaceholder'),
      },
      fieldName: 'name',
      label: $t('page.member.group.name'),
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
      label: $t('page.member.common.createdAt'),
    },
  ];
}

export function useGridColumns(
  onStatusChange: (
    status: SwitchStatusValue,
    row: MemberGroupApi.GroupRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberGroupApi.GroupRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.group.id') },
    { field: 'name', minWidth: 160, title: $t('page.member.group.name') },
    {
      field: 'remark',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.member.common.remark'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['member:group:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.member.common.createdAt'),
    },
    {
      field: 'operation',
      fixed: 'right',
      minWidth: 140,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
