import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberTagApi } from '#/api/member/tag';

import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function useFormSchema(): VbenFormSchema[] {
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
        placeholder: $t('page.member.tag.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.tag.name'),
      rules: 'required',
    },
  ];
}

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.tag.namePlaceholder'),
      },
      fieldName: 'name',
      label: $t('page.member.tag.name'),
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

export function useGridColumns(): VxeTableGridOptions<MemberTagApi.TagRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.tag.id') },
    { field: 'name', minWidth: 200, title: $t('page.member.tag.name') },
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
