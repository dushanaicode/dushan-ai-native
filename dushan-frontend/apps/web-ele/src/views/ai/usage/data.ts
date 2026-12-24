import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiUsageApi } from '#/api/ai/usage';

import { h } from 'vue';

import { ElTag } from 'element-plus';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function useGridFormSchema(): VbenFormSchema[] {
  const end = Date.now();
  const id = z
    .string()
    .regex(/^[1-9]\d{0,18}$/, $t('ai.idRule'))
    .optional()
    .or(z.literal(''));
  return [
    {
      fieldName: 'period',
      formItemClass: 'lg:col-span-2 xl:col-span-1',
      label: $t('ai.period'),
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: false,
        type: 'datetimerange',
      },
      defaultValue: [end - 86_400_000, end].map((time) =>
        new Date(time).toISOString().slice(0, 19),
      ),
      rules: z
        .tuple([z.string(), z.string()])
        .refine(([start, end]) => start < end, $t('ai.periodRule')),
    },
    {
      fieldName: 'userId',
      label: $t('ai.userId'),
      component: 'Input',
      componentProps: { clearable: true, maxlength: 19 },
      rules: id,
    },
    {
      fieldName: 'modelId',
      label: $t('ai.modelId'),
      component: 'Input',
      componentProps: { clearable: true, maxlength: 19 },
      rules: id,
    },
  ];
}
export function useGridColumns(): VxeTableGridOptions<AiUsageApi.Usage>['columns'] {
  return [
    {
      field: 'createTime',
      title: $t('ai.time'),
      minWidth: 156,
      formatter: 'formatDateTime',
    },
    {
      field: 'userName',
      title: $t('ai.employee'),
      minWidth: 125,
      formatter: ({ row }) =>
        row.userName === null ? $t('ai.staffUnavailable') : row.userName,
    },
    { field: 'modelName', title: $t('ai.model'), minWidth: 150 },
    {
      field: 'state',
      title: $t('ai.status'),
      minWidth: 78,
      slots: {
        default: ({ row }) =>
          row.state === 'failed'
            ? [h(ElTag, { type: 'danger' }, () => $t('ai.call.failed'))]
            : [$t('ai.call.' + row.state)],
      },
    },
    {
      field: 'meter',
      title: $t('ai.meter'),
      minWidth: 76,
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.AI_USAGE_METER },
      },
    },
    {
      field: 'inputTokens',
      title: $t('ai.input'),
      minWidth: 68,
      formatter: ({ cellValue }) => cellValue ?? '—',
    },
    {
      field: 'outputTokens',
      title: $t('ai.output'),
      minWidth: 68,
      formatter: ({ cellValue }) => cellValue ?? '—',
    },
    {
      field: 'elapsedMs',
      title: $t('ai.elapsed'),
      minWidth: 80,
      formatter: ({ cellValue }) => cellValue ?? '—',
    },
    {
      field: 'errorCode',
      title: $t('ai.errorCode'),
      minWidth: 250,
      showOverflow: false,
      slots: {
        default: ({ row }) => {
          if (row.errorCode === null && row.state !== 'failed') return ['—'];
          const reason = row.errorText ?? $t('ai.failureHint');
          return row.errorCode === null
            ? [reason]
            : [
                reason,
                h(
                  'div',
                  { class: 'text-muted-foreground text-xs' },
                  String(row.errorCode),
                ),
              ];
        },
      },
    },
  ];
}
