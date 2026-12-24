import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraApiAccessLogApi } from '#/api/infra/api-access-log';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { JsonViewer } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function formatDuration(duration?: number) {
  if (typeof duration !== 'number' || !Number.isFinite(duration)) {
    throw new TypeError($t('page.infra.apiAccessLog.invalidDuration'));
  }
  return `${duration} ms`;
}

function formatResult(row: InfraApiAccessLogApi.ApiAccessLogRespVO) {
  return row.resultCode === 0
    ? $t('page.infra.apiAccessLog.success')
    : $t('page.infra.apiAccessLog.failure', [
        row.resultCode,
        row.resultMsg ? `, ${row.resultMsg}` : '',
      ]);
}

/** API 访问日志搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('page.infra.apiLog.enterUserId'),
      },
      fieldName: 'userId',
      label: $t('page.infra.apiLog.userId'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
        placeholder: $t('page.infra.apiLog.selectUserType'),
      }),
      fieldName: 'userType',
      label: $t('page.infra.apiLog.userType'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.apiLog.enterAppName'),
      },
      fieldName: 'applicationName',
      label: $t('page.infra.apiLog.appName'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.apiLog.enterRequestUrl'),
      },
      fieldName: 'requestUrl',
      label: $t('page.infra.apiLog.requestUrl'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'beginTime',
      label: $t('page.infra.apiAccessLog.requestTime'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        clearable: true,
        controls: false,
        min: 0,
        placeholder: $t('page.infra.apiAccessLog.enterMinDuration'),
      },
      fieldName: 'duration',
      label: $t('page.infra.apiAccessLog.duration'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        clearable: true,
        controls: false,
        placeholder: $t('page.infra.apiAccessLog.enterResultCode'),
      },
      fieldName: 'resultCode',
      label: $t('page.infra.apiAccessLog.resultCode'),
    },
  ];
}

/** API 访问日志表格列 */
export function useGridColumns(): VxeTableGridOptions<InfraApiAccessLogApi.ApiAccessLogRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.infra.apiLog.logId'),
    },
    {
      field: 'traceId',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.infra.apiLog.traceId'),
    },
    {
      field: 'userId',
      minWidth: 100,
      title: $t('page.infra.apiLog.userId'),
    },
    {
      slots: {
        default: ({ row }) =>
          row.userType === 0
            ? '-'
            : h(DictTag, { type: DICT_TYPE.USER_TYPE, value: row.userType }),
      },
      field: 'userType',
      minWidth: 110,
      title: $t('page.infra.apiLog.userType'),
    },
    {
      field: 'applicationName',
      minWidth: 140,
      title: $t('page.infra.apiLog.appName'),
    },
    {
      field: 'requestMethod',
      minWidth: 90,
      title: $t('page.infra.apiLog.requestMethod'),
    },
    {
      field: 'requestUrl',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.infra.apiLog.requestUrl'),
    },
    {
      field: 'beginTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.apiAccessLog.requestTime'),
    },
    {
      field: 'duration',
      formatter: ({ row }) => formatDuration(row.duration),
      minWidth: 110,
      title: $t('page.infra.apiAccessLog.duration'),
    },
    {
      field: 'resultCode',
      formatter: ({ row }) => formatResult(row),
      minWidth: 160,
      title: $t('page.infra.apiAccessLog.result'),
    },
    {
      field: 'operateModule',
      minWidth: 140,
      title: $t('page.infra.apiAccessLog.operationModule'),
    },
    {
      field: 'operateName',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.apiAccessLog.operationName'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_OPERATE_TYPE },
      },
      field: 'operateType',
      minWidth: 110,
      title: $t('page.infra.apiAccessLog.operationType'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 90,
    },
  ];
}

/** API 访问日志详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.infra.apiLog.logId') },
    { field: 'traceId', label: $t('page.infra.apiLog.traceId'), span: 2 },
    { field: 'applicationName', label: $t('page.infra.apiLog.appName') },
    { field: 'userId', label: $t('page.infra.apiLog.userId') },
    {
      content: (data) =>
        data.userType === 0
          ? '-'
          : h(DictTag, {
              type: DICT_TYPE.USER_TYPE,
              value: data.userType,
            }),
      field: 'userType',
      label: $t('page.infra.apiLog.userType'),
    },
    { field: 'userIp', label: $t('page.infra.apiLog.userIp') },
    { field: 'userAgent', label: $t('page.infra.apiLog.userAgent'), span: 2 },
    {
      content: (data) => `${data.requestMethod} ${data.requestUrl}`,
      field: 'requestMethod',
      label: $t('page.infra.apiLog.requestInfo'),
      span: 2,
    },
    {
      content: (data) =>
        h(JsonViewer, {
          previewMode: true,
          value: data.requestParams,
        }),
      field: 'requestParams',
      label: $t('page.infra.apiLog.requestParams'),
      span: 2,
    },
    {
      content: (data) =>
        h(JsonViewer, {
          previewMode: true,
          value: data.responseBody,
        }),
      field: 'responseBody',
      label: $t('page.infra.apiAccessLog.response'),
      span: 2,
    },
    {
      content: (data) =>
        `${formatDateTime(data.beginTime)} ~ ${formatDateTime(data.endTime)}`,
      field: 'beginTime',
      label: $t('page.infra.apiAccessLog.requestTime'),
      span: 2,
    },
    {
      content: (data) => formatDuration(data.duration),
      field: 'duration',
      label: $t('page.infra.apiAccessLog.requestDuration'),
    },
    {
      content: (data) =>
        formatResult(data as InfraApiAccessLogApi.ApiAccessLogRespVO),
      field: 'resultCode',
      label: $t('page.infra.apiAccessLog.result'),
    },
    {
      field: 'operateModule',
      label: $t('page.infra.apiAccessLog.operationModule'),
    },
    {
      field: 'operateName',
      label: $t('page.infra.apiAccessLog.operationName'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.INFRA_OPERATE_TYPE,
          value: data.operateType,
        }),
      field: 'operateType',
      label: $t('page.infra.apiAccessLog.operationType'),
    },
  ];
}
