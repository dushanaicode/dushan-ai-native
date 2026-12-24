import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberLevelRecordApi } from '#/api/member/level-record';
import type { DescriptionItemSchema } from '#/components';

import { formatDateTime } from '@vben/utils';

import { getSimpleMemberLevelList } from '#/api/member/level';
import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

import { levelDescription } from '../record-text';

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
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberLevelList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('page.member.user.levelPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'levelId',
      label: $t('page.member.user.level'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.levelRecord.changedAt'),
    },
  ];
}

export function useGridColumns(): VxeTableGridOptions<MemberLevelRecordApi.LevelRecordRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.common.recordId') },
    { field: 'userId', minWidth: 160, title: $t('page.member.user.id') },
    {
      field: 'nickname',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 130,
      title: $t('page.member.user.nickname'),
    },
    { field: 'level', minWidth: 90, title: $t('page.member.level.number') },
    {
      field: 'discountPercent',
      formatter: ({ cellValue }) => `${cellValue}%`,
      minWidth: 100,
      title: $t('page.member.level.discount'),
    },
    {
      field: 'experience',
      minWidth: 100,
      title: $t('page.member.experienceRecord.delta'),
    },
    {
      field: 'userExperience',
      minWidth: 110,
      title: $t('page.member.experienceRecord.total'),
    },
    {
      field: 'description',
      formatter: ({ row }) => levelDescription(row.description),
      minWidth: 200,
      showOverflow: 'tooltip',
      title: $t('page.member.levelRecord.description'),
    },
    {
      field: 'remark',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.member.levelRecord.reason'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.member.levelRecord.changedAt'),
    },
    {
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
      width: 90,
    },
  ];
}

export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.member.common.recordId') },
    { field: 'userId', label: $t('page.member.user.id') },
    {
      content: (data) => data.nickname ?? '-',
      field: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      content: (data) => data.levelId ?? '-',
      field: 'levelId',
      label: $t('page.member.level.id'),
    },
    { field: 'level', label: $t('page.member.level.number') },
    {
      content: (data) => `${data.discountPercent}%`,
      field: 'discountPercent',
      label: $t('page.member.level.discount'),
    },
    { field: 'experience', label: $t('page.member.experienceRecord.delta') },
    {
      field: 'userExperience',
      label: $t('page.member.experienceRecord.total'),
    },
    {
      content: (data) => levelDescription(data.description),
      field: 'description',
      label: $t('page.member.levelRecord.description'),
      span: 2,
    },
    {
      content: (data) => data.remark ?? '-',
      field: 'remark',
      label: $t('page.member.levelRecord.reason'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data.createTime) as string,
      field: 'createTime',
      label: $t('page.member.levelRecord.changedAt'),
      span: 2,
    },
  ];
}
