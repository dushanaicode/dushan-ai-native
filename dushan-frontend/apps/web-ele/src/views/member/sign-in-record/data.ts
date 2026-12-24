import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSignInRecordApi } from '#/api/member/sign-in-record';

import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('page.member.common.memberIdPlaceholder'),
      },
      fieldName: 'userId',
      label: $t('page.member.user.id'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.nicknamePlaceholder'),
      },
      fieldName: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        clearable: true,
        controls: false,
        min: 1,
        placeholder: $t('page.member.signIn.streakPlaceholder'),
        precision: 0,
      },
      fieldName: 'day',
      label: $t('page.member.signIn.days'),
    },
    {
      component: 'DatePicker',
      componentProps: {
        clearable: true,
        endPlaceholder: $t('page.member.signIn.endDate'),
        format: 'YYYY-MM-DD',
        rangeSeparator: $t('page.member.signIn.to'),
        startPlaceholder: $t('page.member.signIn.startDate'),
        type: 'daterange',
        valueFormat: 'YYYY-MM-DD',
      },
      fieldName: 'signDate',
      label: $t('page.member.signIn.date'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.signIn.time'),
    },
  ];
}

export function useGridColumns(): VxeTableGridOptions<MemberSignInRecordApi.SignInRecordRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.common.recordId') },
    { field: 'userId', minWidth: 160, title: $t('page.member.user.id') },
    {
      field: 'nickname',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 130,
      title: $t('page.member.user.nickname'),
    },
    {
      field: 'day',
      formatter: ({ cellValue }) => $t('page.member.signIn.day', [cellValue]),
      minWidth: 120,
      title: $t('page.member.signIn.streak'),
    },
    { field: 'signDate', minWidth: 130, title: $t('page.member.signIn.date') },
    {
      field: 'point',
      minWidth: 100,
      title: $t('page.member.signIn.earnedPoints'),
    },
    {
      field: 'experience',
      minWidth: 100,
      title: $t('page.member.signIn.earnedExperience'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.member.signIn.time'),
    },
  ];
}
