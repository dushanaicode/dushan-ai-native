import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraJobApi } from '#/api/infra/job';
import type { DescriptionItemSchema } from '#/components';

import { h, markRaw, ref } from 'vue';

import { i18n } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import { ElTimeline, ElTimelineItem } from 'element-plus';

import { z } from '#/adapter/form';
import { CronTab, DictTag } from '#/components';
import { parseCron } from '#/components/cron-tab/cron';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraJobStatusEnum } from '#/constants/enums';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { buildDocUrl, useDocLinkConfig } from '#/services/doc-links';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export const JOB_RETRY_COUNT_MAX = 100;
export const JOB_RETRY_INTERVAL_MAX = 86_400_000;
export const JOB_MONITOR_TIMEOUT_MAX = 2_147_483_647;

// 共享解析器的错误只有中文。英文沿用 CRON 编辑器的校验提示。
export function cronErrorMessage(error: Error) {
  return i18n.global.locale.value === 'zh-CN'
    ? error.message
    : $t('utils.cron.invalid');
}

export function formatMonitorTimeout(value?: null | number) {
  if (value === undefined || value === null) {
    return $t('page.infra.job.disabled');
  }
  if (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= 1 &&
    value <= JOB_MONITOR_TIMEOUT_MAX
  ) {
    return `${value} ms`;
  }
  return $t('page.infra.job.invalidTimeout', [String(value)]);
}

function renderNextTimes(data: unknown) {
  const nextTimes = (data as undefined | { nextTimes?: string[] })?.nextTimes;
  if (!nextTimes?.length) {
    return $t('page.infra.job.noNextRuns');
  }

  return h(ElTimeline, {}, () =>
    nextTimes.map((time) => h(ElTimelineItem, {}, () => formatDateTime(time))),
  );
}

const retentionHandlers = new Set([
  'infra.job.log.clean',
  'infra.log.access.clean',
  'infra.log.error.clean',
  'member.user.retention.clean',
  'system.sms.clean',
]);

/** 新增/编辑定时任务表单 */
export function useFormSchema(): VbenFormSchema[] {
  const isRetentionJob = ref(false);
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.job.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.job.name'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.job.enterHandler'),
      },
      defaultValue: '',
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({ disabled: !!values.id }),
      },
      fieldName: 'handlerName',
      label: $t('page.infra.job.handler'),
      rules: z
        .string()
        .min(1, $t('page.infra.job.enterHandler'))
        .regex(/^[a-z]/, $t('page.infra.job.handlerStart'))
        .regex(/^[a-z0-9_.:-]*$/, $t('page.infra.job.handlerCharacters'))
        .max(128, $t('page.infra.job.handlerLength')),
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.job.enterParams'),
        rows: 3,
      },
      dependencies: {
        triggerFields: ['handlerName'],
        trigger({ handlerName }) {
          isRetentionJob.value = retentionHandlers.has(handlerName);
        },
      },
      description: () => {
        if (!isRetentionJob.value) return '';
        const { docSite } = useDocLinkConfig();
        if (!docSite) return '';

        const locale = i18n.global.locale.value === 'zh-CN' ? 'zh-hans' : 'en';
        const path = `${locale}/dushan-ai-native/guide/deployment/data-retention`;
        return h(
          'a',
          {
            class: 'text-primary hover:underline',
            href: buildDocUrl(docSite, path, {
              channel: 'doc_alert',
              content: path,
            }),
            rel: 'noopener noreferrer',
            target: '_blank',
          },
          $t('page.infra.job.retentionGuide'),
        );
      },
      fieldName: 'handlerParam',
      formItemClass: 'col-span-2',
      label: $t('page.infra.job.params'),
    },
    {
      component: markRaw(CronTab),
      componentProps: {
        placeholder: $t('page.infra.job.enterFivePartCron'),
      },
      defaultValue: '* * * * *',
      fieldName: 'cronExpression',
      formItemClass: 'col-span-2',
      label: $t('page.infra.job.cron'),
      rules: z
        .string()
        .min(1, $t('page.infra.job.enterCron'))
        .superRefine((value, ctx) => {
          try {
            parseCron(value);
          } catch (error) {
            ctx.addIssue({
              code: z.ZodIssueCode.custom,
              message:
                error instanceof Error
                  ? cronErrorMessage(error)
                  : $t('page.infra.job.invalidCron'),
            });
          }
        }),
    },
    {
      component: 'InputNumber',
      componentProps: {
        placeholder: $t('page.infra.job.retryHint'),
        precision: 0,
      },
      defaultValue: 0,
      fieldName: 'retryCount',
      label: $t('page.infra.common.retries'),
      rules: z
        .number({ required_error: $t('page.infra.job.enterRetries') })
        .int($t('page.infra.job.retriesInteger'))
        .min(0, $t('page.infra.job.minRetries'))
        .max(
          JOB_RETRY_COUNT_MAX,
          $t('page.infra.job.maxRetries', [JOB_RETRY_COUNT_MAX]),
        ),
    },
    {
      component: 'InputNumber',
      componentProps: {
        placeholder: $t('page.infra.job.intervalHint'),
        precision: 0,
      },
      defaultValue: 0,
      fieldName: 'retryInterval',
      label: $t('page.infra.job.retryInterval'),
      rules: z
        .number({ required_error: $t('page.infra.job.enterInterval') })
        .int($t('page.infra.job.intervalInteger'))
        .min(0, $t('page.infra.job.minInterval'))
        .max(
          JOB_RETRY_INTERVAL_MAX,
          $t('page.infra.job.maxInterval', [JOB_RETRY_INTERVAL_MAX]),
        ),
    },
    {
      component: 'InputNumber',
      componentProps: {
        placeholder: $t('page.infra.job.timeoutHint'),
        precision: 0,
      },
      fieldName: 'monitorTimeout',
      label: $t('page.infra.job.monitorTimeout'),
      rules: z
        .union([
          z.undefined(),
          z.null(),
          z.literal(''),
          z
            .number()
            .int($t('page.infra.job.timeoutInteger'))
            .min(1, $t('page.infra.job.minTimeout'))
            .max(
              JOB_MONITOR_TIMEOUT_MAX,
              $t('page.infra.job.maxTimeout', [JOB_MONITOR_TIMEOUT_MAX]),
            ),
        ])
        .optional(),
    },
  ];
}

/** 定时任务搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.job.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.job.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_JOB_STATUS,
          'number',
        ),
        placeholder: $t('page.infra.job.selectStatus'),
      }),
      fieldName: 'status',
      label: $t('page.infra.job.jobStatus'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.job.enterHandler'),
      },
      fieldName: 'handlerName',
      label: $t('page.infra.job.handler'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}

/** 定时任务表格列 */
export function useGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: InfraJobApi.JobRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<InfraJobApi.JobRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.infra.job.jobId'),
    },
    {
      field: 'name',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.infra.job.name'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['infra:job:update'],
          change: onStatusChange,
          activeValue: InfraJobStatusEnum.NORMAL,
          inactiveValue: InfraJobStatusEnum.STOP,
        },
      },
      field: 'status',
      minWidth: 100,
      title: $t('page.infra.job.jobStatus'),
    },
    {
      field: 'handlerName',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.job.handler'),
    },
    {
      field: 'handlerParam',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.job.params'),
    },
    {
      field: 'cronExpression',
      minWidth: 150,
      title: $t('page.infra.job.cron'),
    },
    {
      field: 'retryCount',
      minWidth: 90,
      title: $t('page.infra.common.retries'),
    },
    {
      field: 'retryInterval',
      minWidth: 120,
      title: $t('page.infra.job.intervalMs'),
    },
    {
      field: 'monitorTimeout',
      formatter: ({ row }) => formatMonitorTimeout(row.monitorTimeout),
      minWidth: 130,
      title: $t('page.infra.job.monitorTimeout'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.common.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 220,
    },
  ];
}

/** 定时任务详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.infra.job.jobId') },
    { field: 'name', label: $t('page.infra.job.name') },
    {
      content: (data) => {
        if (typeof data.status !== 'number' || !Number.isFinite(data.status)) {
          throw new TypeError($t('page.infra.job.missingStatus'));
        }
        return h(DictTag, {
          type: DICT_TYPE.INFRA_JOB_STATUS,
          value: data.status,
        });
      },
      field: 'status',
      label: $t('page.infra.job.jobStatus'),
    },
    { field: 'handlerName', label: $t('page.infra.job.handler') },
    { field: 'handlerParam', label: $t('page.infra.job.params'), span: 2 },
    { field: 'cronExpression', label: $t('page.infra.job.cron') },
    { field: 'retryCount', label: $t('page.infra.common.retries') },
    {
      content: (data) => {
        if (
          typeof data.retryInterval !== 'number' ||
          !Number.isFinite(data.retryInterval)
        ) {
          throw new TypeError($t('page.infra.job.missingInterval'));
        }
        return `${data.retryInterval} ms`;
      },
      field: 'retryInterval',
      label: $t('page.infra.job.retryInterval'),
    },
    {
      content: (data) => formatMonitorTimeout(data.monitorTimeout),
      field: 'monitorTimeout',
      label: $t('page.infra.job.monitorTimeout'),
    },
    {
      content: renderNextTimes,
      field: 'nextTimes',
      label: $t('page.infra.job.nextRuns'),
      span: 2,
    },
    {
      content: (data) => formatDateTime(data.createTime),
      field: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}
