import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraMqApi } from '#/api/infra/mq';
import type { DescriptionItemSchema } from '#/components';

import { formatDateTime } from '@vben/utils';

import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** MQ 消息定义表单 */
export function useFormSchema(): VbenFormSchema[] {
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
        placeholder: $t('page.infra.mq.topicHint'),
        disabled: true,
      },
      fieldName: 'topic',
      label: $t('page.infra.mq.topic'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: {
        options: [],
        placeholder: $t('page.infra.mq.selectConsumer'),
      },
      fieldName: 'consumer',
      label: $t('page.infra.mq.consumer'),
      rules: 'selectRequired',
    },
    {
      component: 'InputNumber',
      componentProps: {
        disabled: true,
        min: 0,
        placeholder: $t('page.infra.mq.retryHint'),
      },
      fieldName: 'retryCount',
      label: $t('page.infra.common.retries'),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.mq.enterDescription'),
        rows: 4,
        type: 'textarea',
      },
      fieldName: 'description',
      label: $t('page.infra.mq.description'),
    },
  ];
}

/** MQ 消息定义搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.mq.enterTopic'),
      },
      fieldName: 'topic',
      label: $t('page.infra.mq.topic'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.mq.enterConsumer'),
      },
      fieldName: 'consumer',
      label: $t('page.infra.mq.consumer'),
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

/** MQ 消息定义表格列 */
export function useGridColumns(): VxeTableGridOptions<InfraMqApi.MqRespVO>['columns'] {
  return [
    {
      fixed: 'left',
      type: 'checkbox',
      width: 60,
    },
    {
      field: 'id',
      minWidth: 80,
      title: $t('page.infra.common.id'),
    },
    {
      field: 'topic',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.infra.mq.topic'),
    },
    {
      field: 'consumer',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.mq.consumer'),
    },
    {
      field: 'retryCount',
      minWidth: 100,
      title: $t('page.infra.common.retries'),
    },
    {
      field: 'description',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.mq.description'),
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

/** MQ 消息定义详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.infra.common.id') },
    { field: 'topic', label: $t('page.infra.mq.topic') },
    { field: 'consumer', label: $t('page.infra.mq.consumer') },
    { field: 'retryCount', label: $t('page.infra.common.retries') },
    { field: 'description', label: $t('page.infra.mq.description'), span: 2 },
    {
      content: (data) => formatDateTime(data?.createTime),
      field: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}
