import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraJobLogApi } from '#/api/infra/job/log';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function formatJobLogDuration(
  row: Pick<InfraJobLogApi.JobLogRespVO, 'duration' | 'endTime'>,
): string {
  if (typeof row.duration === 'number' && Number.isFinite(row.duration)) {
    return `${row.duration} ms`;
  }
  if (!row.endTime && (row.duration === null || row.duration === undefined)) {
    return $t('infraTools.jobLogPage.unfinished');
  }
  throw new Error($t('infraTools.jobLogPage.invalidDuration'));
}

function formatExecuteTime(row: InfraJobLogApi.JobLogRespVO) {
  return `${formatDateTime(row.beginTime)} ~ ${row.endTime ? formatDateTime(row.endTime) : '-'}`;
}

/** 定时任务日志搜索表单 */
export function useGridFormSchema(defaultJobId?: string): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('infraTools.jobLogPage.enterJobId'),
      },
      defaultValue: defaultJobId,
      fieldName: 'jobId',
      label: $t('infraTools.jobLogPage.jobId'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('infraTools.jobLogPage.enterHandler'),
      },
      fieldName: 'handlerName',
      label: $t('infraTools.jobLogPage.handler'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'beginEndTime',
      label: $t('infraTools.jobLogPage.executionTime'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_JOB_LOG_STATUS,
          'number',
        ),
        placeholder: $t('infraTools.jobLogPage.selectStatus'),
      }),
      fieldName: 'status',
      label: $t('infraTools.jobLogPage.executionStatus'),
    },
  ];
}

/** 定时任务日志表格列 */
export function useGridColumns(): VxeTableGridOptions<InfraJobLogApi.JobLogRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('infraTools.jobLogPage.logId'),
    },
    {
      field: 'jobId',
      minWidth: 100,
      title: $t('infraTools.jobLogPage.jobId'),
    },
    {
      field: 'handlerName',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.jobLogPage.handler'),
    },
    {
      field: 'handlerParam',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('infraTools.jobLogPage.params'),
    },
    {
      field: 'executeIndex',
      minWidth: 100,
      title: $t('infraTools.jobLogPage.attempt'),
    },
    {
      field: 'beginTime',
      formatter: ({ row }) => formatExecuteTime(row),
      minWidth: 280,
      title: $t('infraTools.jobLogPage.executionTime'),
    },
    {
      field: 'duration',
      formatter: ({ row }) => formatJobLogDuration(row),
      minWidth: 110,
      title: $t('infraTools.jobLogPage.duration'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_JOB_LOG_STATUS },
      },
      field: 'status',
      minWidth: 110,
      title: $t('infraTools.jobLogPage.executionStatus'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('infraTools.jobLogPage.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('infraTools.jobLogPage.actions'),
      width: 90,
    },
  ];
}

/** 定时任务日志详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('infraTools.jobLogPage.logId') },
    { field: 'jobId', label: $t('infraTools.jobLogPage.jobId') },
    { field: 'handlerName', label: $t('infraTools.jobLogPage.handler') },
    {
      field: 'handlerParam',
      label: $t('infraTools.jobLogPage.params'),
      span: 2,
    },
    { field: 'executeIndex', label: $t('infraTools.jobLogPage.attempt') },
    {
      content: (data) =>
        `${formatDateTime(data.beginTime)} ~ ${
          data.endTime ? formatDateTime(data.endTime) : '-'
        }`,
      field: 'beginTime',
      label: $t('infraTools.jobLogPage.executionTime'),
      span: 2,
    },
    {
      content: (data) => formatJobLogDuration(data),
      field: 'duration',
      label: $t('infraTools.jobLogPage.duration'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.INFRA_JOB_LOG_STATUS,
          value: data.status,
        }),
      field: 'status',
      label: $t('infraTools.jobLogPage.executionStatus'),
    },
    {
      content: (data) =>
        h(
          'pre',
          {
            class:
              'max-h-80 overflow-auto whitespace-pre-wrap break-all text-sm leading-6',
          },
          data.result || '-',
        ),
      field: 'result',
      label: $t('infraTools.jobLogPage.executionResult'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data.createTime),
      field: 'createTime',
      label: $t('infraTools.jobLogPage.createdAt'),
    },
  ];
}
