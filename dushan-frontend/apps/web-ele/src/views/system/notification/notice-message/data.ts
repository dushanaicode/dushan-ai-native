import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemNoticeMessageApi } from '#/api/system/notification/notice-message';

import { $t } from '@vben/locales';

import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function stripHtml(value?: string) {
  return (value || '')
    .replaceAll(/<[^>]*>/g, '')
    .replaceAll('&nbsp;', ' ')
    .trim();
}

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.notice.name'),
        ]),
      },
      fieldName: 'noticeTitle',
      label: $t('page.system.notice.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_NOTICE_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.notice.type'),
        ]),
      }),
      fieldName: 'noticeType',
      label: $t('page.system.notice.type'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.message.readStatus'),
        ]),
      }),
      fieldName: 'readStatus',
      label: $t('page.system.message.readStatus'),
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

export function useGridColumns(): VxeTableGridOptions<SystemNoticeMessageApi.NoticeMessageRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.messageId'),
    },
    {
      field: 'noticeTitle',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.notice.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_NOTICE_TYPE },
      },
      field: 'noticeType',
      minWidth: 100,
      title: $t('page.system.notice.type'),
    },
    {
      field: 'noticeContent',
      formatter: ({ cellValue }) => stripHtml(cellValue),
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.notice.content'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'readStatus',
      minWidth: 100,
      title: $t('page.system.message.readStatus'),
    },
    {
      field: 'readTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.message.readTime'),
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
