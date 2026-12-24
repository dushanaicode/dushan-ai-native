import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberPointRecordApi } from '#/api/member/point-record';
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
          DICT_TYPE.MEMBER_POINT_BIZ_TYPE,
          'number',
        ),
        placeholder: $t('page.member.common.businessTypePlaceholder'),
      }),
      fieldName: 'bizType',
      label: $t('page.member.common.businessType'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_POINT_ACTION,
          'number',
        ),
        placeholder: $t('page.member.pointRecord.actionPlaceholder'),
      }),
      fieldName: 'action',
      label: $t('page.member.pointRecord.action'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.pointRecord.titlePlaceholder'),
      },
      fieldName: 'title',
      label: $t('page.member.pointRecord.title'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.pointRecord.occurredAt'),
    },
  ];
}

export function useGridColumns(): VxeTableGridOptions<MemberPointRecordApi.PointRecordRespVO>['columns'] {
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
        props: { type: DICT_TYPE.MEMBER_POINT_BIZ_TYPE },
      },
      field: 'bizType',
      minWidth: 120,
      title: $t('page.member.common.businessType'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.MEMBER_POINT_ACTION },
      },
      field: 'action',
      minWidth: 100,
      title: $t('page.member.pointRecord.action'),
    },
    {
      field: 'title',
      formatter: ({ row }) =>
        recordTitle('pointRecord', row.bizType, row.title),
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.member.common.title'),
    },
    {
      field: 'point',
      minWidth: 110,
      slots: { default: 'point' },
      title: $t('page.member.user.pointDelta'),
    },
    {
      field: 'totalPoint',
      minWidth: 110,
      title: $t('page.member.pointRecord.total'),
    },
    {
      field: 'expireTime',
      formatter: 'formatDateTime',
      minWidth: 170,
      title: $t('page.member.pointRecord.expiresAt'),
    },
    {
      field: 'remainingPoint',
      minWidth: 100,
      title: $t('page.member.pointRecord.remaining'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.member.pointRecord.occurredAt'),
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
    { field: 'bizId', label: $t('page.member.pointRecord.businessCode') },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.MEMBER_POINT_BIZ_TYPE,
          value: data.bizType,
        }),
      field: 'bizType',
      label: $t('page.member.common.businessType'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.MEMBER_POINT_ACTION,
          value: data.action,
        }),
      field: 'action',
      label: $t('page.member.pointRecord.action'),
    },
    {
      content: (data) => recordTitle('pointRecord', data.bizType, data.title),
      field: 'title',
      label: $t('page.member.pointRecord.title'),
      span: 2,
    },
    {
      content: (data) =>
        data.point > 0 ? `+${data.point}` : String(data.point),
      field: 'point',
      label: $t('page.member.user.pointDelta'),
    },
    { field: 'totalPoint', label: $t('page.member.pointRecord.total') },
    {
      field: 'remainingPoint',
      label: $t('page.member.pointRecord.remainingPoints'),
    },
    {
      content: (data) =>
        data.expireTime ? (formatDateTime(data.expireTime) as string) : '-',
      field: 'expireTime',
      label: $t('page.member.pointRecord.expiresAt'),
    },
    {
      content: (data) =>
        recordDescription(
          'pointRecord',
          data.bizType,
          data.point,
          data.description,
        ),
      field: 'description',
      label: $t('page.member.pointRecord.description'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data.createTime) as string,
      field: 'createTime',
      label: $t('page.member.pointRecord.occurredAt'),
      span: 2,
    },
  ];
}
