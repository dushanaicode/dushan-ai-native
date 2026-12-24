import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberExperienceRecordApi } from '#/api/member/experience-record';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

import { recordDescription, recordTitle } from '../record-text';

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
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
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_EXPERIENCE_BIZ_TYPE,
          'number',
        ),
        placeholder: $t('page.member.common.businessTypePlaceholder'),
      }),
      fieldName: 'bizType',
      label: $t('page.member.common.businessType'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.common.businessIdPlaceholder'),
      },
      fieldName: 'bizId',
      label: $t('page.member.common.businessId'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.common.titlePlaceholder'),
      },
      fieldName: 'title',
      label: $t('page.member.common.title'),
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

export function useGridColumns(): VxeTableGridOptions<MemberExperienceRecordApi.ExperienceRecordRespVO>['columns'] {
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
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.MEMBER_EXPERIENCE_BIZ_TYPE },
      },
      field: 'bizType',
      minWidth: 120,
      title: $t('page.member.common.businessType'),
    },
    {
      field: 'title',
      formatter: ({ row }) =>
        recordTitle('experienceRecord', row.bizType, row.title),
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.member.common.title'),
    },
    {
      field: 'experience',
      minWidth: 110,
      slots: { default: 'experience' },
      title: $t('page.member.experienceRecord.delta'),
    },
    {
      field: 'totalExperience',
      minWidth: 120,
      title: $t('page.member.experienceRecord.total'),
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
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.MEMBER_EXPERIENCE_BIZ_TYPE,
          value: data.bizType,
        }),
      field: 'bizType',
      label: $t('page.member.common.businessType'),
    },
    { field: 'bizId', label: $t('page.member.common.businessId') },
    {
      content: (data) =>
        recordTitle('experienceRecord', data.bizType, data.title),
      field: 'title',
      label: $t('page.member.common.title'),
    },
    {
      content: (data) =>
        data.experience > 0 ? `+${data.experience}` : String(data.experience),
      field: 'experience',
      label: $t('page.member.experienceRecord.delta'),
    },
    {
      field: 'totalExperience',
      label: $t('page.member.experienceRecord.total'),
    },
    {
      content: (data) =>
        recordDescription(
          'experienceRecord',
          data.bizType,
          data.experience,
          data.description,
        ),
      field: 'description',
      label: $t('page.member.common.description'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data.createTime) as string,
      field: 'createTime',
      label: $t('page.member.common.createdAt'),
      span: 2,
    },
  ];
}
