import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraMqLogApi } from '#/api/infra/mq/log';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function formatDuration(duration?: null | number) {
  return duration === undefined || duration === null ? '-' : `${duration} ms`;
}

function formatConsumeTime(row: InfraMqLogApi.MqLogRespVO) {
  return `${formatDateTime(row.beginTime)} ~ ${
    row.endTime ? formatDateTime(row.endTime) : '-'
  }`;
}

function formatPayload(payload: unknown) {
  if (payload === undefined || payload === null || payload === '') {
    return '-';
  }

  return typeof payload === 'string'
    ? payload
    : JSON.stringify(payload, null, 2);
}

/** MQ 消费日志搜索表单 */
export function useGridFormSchema(defaultConsumer?: string): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.mqLogPage.enterConsumer'),
      },
      defaultValue: defaultConsumer,
      fieldName: 'consumer',
      label: $t('infraTools.mqLogPage.consumer'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.mqLogPage.enterMessageId'),
      },
      fieldName: 'messageId',
      label: $t('infraTools.mqLogPage.messageId'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'beginEndTime',
      label: $t('infraTools.mqLogPage.consumptionTime'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_MQ_LOG_STATUS,
          'number',
        ),
        placeholder: $t('infraTools.mqLogPage.selectStatus'),
      }),
      fieldName: 'status',
      label: $t('infraTools.mqLogPage.consumptionStatus'),
    },
  ];
}

/** MQ 消费日志表格列 */
export function useGridColumns(): VxeTableGridOptions<InfraMqLogApi.MqLogRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 90,
      title: $t('infraTools.mqLogPage.logId'),
    },
    {
      field: 'messageId',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('infraTools.mqLogPage.messageId'),
    },
    {
      field: 'topic',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('infraTools.mqLogPage.topic'),
    },
    {
      field: 'consumer',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.mqLogPage.consumer'),
    },
    {
      field: 'executeIndex',
      minWidth: 100,
      title: $t('infraTools.mqLogPage.attempt'),
    },
    {
      field: 'beginTime',
      formatter: ({ row }) => formatConsumeTime(row),
      minWidth: 280,
      title: $t('infraTools.mqLogPage.consumptionTime'),
    },
    {
      field: 'duration',
      formatter: ({ row }) => formatDuration(row.duration),
      minWidth: 110,
      title: $t('infraTools.mqLogPage.duration'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_MQ_LOG_STATUS },
      },
      field: 'status',
      minWidth: 110,
      title: $t('infraTools.mqLogPage.consumptionStatus'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('infraTools.mqLogPage.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('infraTools.mqLogPage.actions'),
      width: 90,
    },
  ];
}

/** MQ 消费日志详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('infraTools.mqLogPage.logId') },
    {
      field: 'messageId',
      label: $t('infraTools.mqLogPage.messageId'),
      span: 2,
    },
    { field: 'topic', label: $t('infraTools.mqLogPage.topic') },
    { field: 'consumer', label: $t('infraTools.mqLogPage.consumer') },
    { field: 'executeIndex', label: $t('infraTools.mqLogPage.attempt') },
    {
      content: (data) =>
        `${formatDateTime(data?.beginTime)} ~ ${
          data?.endTime ? formatDateTime(data.endTime) : '-'
        }`,
      field: 'beginTime',
      label: $t('infraTools.mqLogPage.consumptionTime'),
      span: 2,
    },
    {
      content: (data) => formatDuration(data?.duration),
      field: 'duration',
      label: $t('infraTools.mqLogPage.duration'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.INFRA_MQ_LOG_STATUS,
          value: data?.status,
        }),
      field: 'status',
      label: $t('infraTools.mqLogPage.consumptionStatus'),
    },
    {
      content: (data) =>
        h(
          'pre',
          {
            class:
              'max-h-80 overflow-auto whitespace-pre-wrap break-all text-sm leading-6',
          },
          data?.result || '-',
        ),
      field: 'result',
      label: $t('infraTools.mqLogPage.consumptionResult'),
      span: 2,
    },
    {
      content: (data) =>
        h(
          'pre',
          {
            class:
              'max-h-80 overflow-auto whitespace-pre-wrap break-all text-sm leading-6',
          },
          formatPayload(data?.payload),
        ),
      field: 'payload',
      label: $t('infraTools.mqLogPage.payload'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data?.createTime),
      field: 'createTime',
      label: $t('infraTools.mqLogPage.createdAt'),
    },
  ];
}
