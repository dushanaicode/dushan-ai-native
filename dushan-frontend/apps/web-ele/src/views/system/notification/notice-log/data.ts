import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemNoticeLogApi } from '#/api/system/notification/notice-log';

import { $t } from '@vben/locales';

import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('ui.formRules.required', [$t('page.system.notice.id')]),
      },
      fieldName: 'noticeId',
      label: $t('page.system.notice.id'),
      valueFormat: (value) => value || undefined,
    },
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
          DICT_TYPE.SYSTEM_PUSH_TARGET_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.noticeLog.target'),
        ]),
      }),
      fieldName: 'pushTargetType',
      label: $t('page.system.noticeLog.target'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_NOTICE_PUSH_STATUS,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.noticeLog.status'),
        ]),
      }),
      fieldName: 'pushStatus',
      label: $t('page.system.noticeLog.status'),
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

export function useGridColumns(): VxeTableGridOptions<SystemNoticeLogApi.NoticeLogRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.logId'),
    },
    {
      field: 'noticeId',
      minWidth: 100,
      title: $t('page.system.notice.id'),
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
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_PUSH_TARGET_TYPE },
      },
      field: 'pushTargetType',
      minWidth: 110,
      title: $t('page.system.noticeLog.target'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: {
          multiple: true,
          noWrap: true,
          type: DICT_TYPE.SYSTEM_NOTIFICATION_CHANNEL,
        },
      },
      field: 'pushChannels',
      minWidth: 170,
      title: $t('page.system.notice.channels'),
    },
    {
      field: 'totalCount',
      minWidth: 80,
      title: $t('page.system.noticeLog.total'),
    },
    {
      field: 'successCount',
      minWidth: 90,
      title: $t('page.system.noticeLog.accepted'),
    },
    {
      field: 'finalDeliveredCount',
      minWidth: 90,
      title: $t('utils.notification.pushSummary.finalDeliveredCount'),
    },
    {
      field: 'failCount',
      minWidth: 80,
      title: $t('page.system.noticeLog.failed'),
    },
    {
      field: 'partialFailCount',
      minWidth: 90,
      title: $t('utils.notification.pushSummary.partialFailCount'),
    },
    {
      field: 'skippedCount',
      minWidth: 80,
      title: $t('page.system.noticeLog.skipped'),
    },
    {
      field: 'partialSkippedCount',
      minWidth: 90,
      title: $t('utils.notification.pushSummary.partialSkippedCount'),
    },
    {
      field: 'unknownCount',
      minWidth: 80,
      title: $t('page.system.noticeLog.unknown'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_NOTICE_PUSH_STATUS },
      },
      field: 'pushStatus',
      minWidth: 110,
      title: $t('page.system.noticeLog.status'),
    },
    {
      field: 'publisherInfo',
      formatter: ({ cellValue }) =>
        cellValue?.nickname || cellValue?.username || '-',
      minWidth: 140,
      title: $t('page.system.common.publisher'),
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
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
      width: 100,
    },
  ];
}
