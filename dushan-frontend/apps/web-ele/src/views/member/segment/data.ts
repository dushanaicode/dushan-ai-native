import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSegmentApi } from '#/api/member/segment';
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
        placeholder: $t('page.member.segment.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.segment.name'),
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
        placeholder: $t('page.member.segment.descriptionPlaceholder'),
        rows: 2,
        showWordLimit: true,
      },
      fieldName: 'description',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.segment.description'),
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
        placeholder: $t('page.member.segment.namePlaceholder'),
      },
      fieldName: 'name',
      label: $t('page.member.segment.name'),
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
    row: MemberSegmentApi.SegmentRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberSegmentApi.SegmentRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.segment.id') },
    { field: 'name', minWidth: 150, title: $t('page.member.segment.name') },
    {
      field: 'description',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 200,
      showOverflow: 'tooltip',
      title: $t('page.member.segment.description'),
    },
    {
      field: 'userCount',
      minWidth: 100,
      title: $t('page.member.segment.estimatedCount'),
    },
    {
      field: 'lastCalculateTime',
      formatter: 'formatDateTime',
      minWidth: 170,
      title: $t('page.member.segment.lastCalculated'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['member:segment:update'], change: onStatusChange },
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
      align: 'center',
      field: 'operation',
      fixed: 'right',
      minWidth: 300,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
