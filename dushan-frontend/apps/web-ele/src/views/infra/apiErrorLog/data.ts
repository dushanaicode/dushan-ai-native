import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraApiErrorLogApi } from '#/api/infra/api-error-log';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { JsonViewer } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraApiErrorLogProcessStatusEnum } from '#/constants/enums';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function formatNullableTime(value?: null | string) {
  return value ? formatDateTime(value) : '-';
}

/** API 错误日志搜索表单 */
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
      fieldName: 'exceptionTime',
      label: $t('page.infra.apiErrorLog.exceptionTime'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_API_ERROR_LOG_PROCESS_STATUS,
          'number',
        ),
        placeholder: $t('page.infra.apiErrorLog.selectStatus'),
      }),
      defaultValue: InfraApiErrorLogProcessStatusEnum.INIT,
      fieldName: 'processStatus',
      label: $t('page.infra.apiErrorLog.processStatus'),
    },
  ];
}

/** API 错误日志表格列 */
export function useGridColumns(): VxeTableGridOptions<InfraApiErrorLogApi.ApiErrorLogRespVO>['columns'] {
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
      minWidth: 240,
      showOverflow: 'tooltip',
      title: $t('page.infra.apiLog.requestUrl'),
    },
    {
      field: 'exceptionTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.apiErrorLog.exceptionTime'),
    },
    {
      field: 'exceptionName',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.apiErrorLog.exceptionName'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_API_ERROR_LOG_PROCESS_STATUS },
      },
      field: 'processStatus',
      minWidth: 110,
      title: $t('page.infra.apiErrorLog.processStatus'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 190,
    },
  ];
}

/** API 错误日志详情字段 */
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
      content: (data) => formatDateTime(data.exceptionTime),
      field: 'exceptionTime',
      label: $t('page.infra.apiErrorLog.exceptionTime'),
    },
    {
      field: 'exceptionName',
      label: $t('page.infra.apiErrorLog.exceptionName'),
    },
    {
      field: 'exceptionMessage',
      label: $t('page.infra.apiErrorLog.exceptionMessage'),
      span: 2,
    },
    {
      field: 'exceptionRootCauseMessage',
      label: $t('page.infra.apiErrorLog.rootCause'),
      span: 2,
    },
    {
      field: 'exceptionClassName',
      label: $t('page.infra.apiErrorLog.exceptionClass'),
      span: 2,
    },
    {
      field: 'exceptionFileName',
      label: $t('page.infra.apiErrorLog.exceptionFile'),
    },
    {
      field: 'exceptionMethodName',
      label: $t('page.infra.apiErrorLog.exceptionMethod'),
    },
    {
      field: 'exceptionLineNumber',
      label: $t('page.infra.apiErrorLog.exceptionLine'),
    },
    {
      content: (data) =>
        h(
          'pre',
          {
            class:
              'max-h-[420px] overflow-auto whitespace-pre-wrap rounded border p-3 text-xs leading-5',
          },
          data.exceptionStackTrace || '-',
        ),
      field: 'exceptionStackTrace',
      label: $t('page.infra.apiErrorLog.stackTrace'),
      span: 2,
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.INFRA_API_ERROR_LOG_PROCESS_STATUS,
          value: data.processStatus,
        }),
      field: 'processStatus',
      label: $t('page.infra.apiErrorLog.processStatus'),
    },
    { field: 'processUserId', label: $t('page.infra.apiErrorLog.processedBy') },
    {
      content: (data) => formatNullableTime(data.processTime),
      field: 'processTime',
      label: $t('page.infra.apiErrorLog.processedAt'),
    },
  ];
}
