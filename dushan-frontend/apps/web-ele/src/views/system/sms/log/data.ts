import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSmsLogApi } from '#/api/system/sms/log';

import { $t } from '@vben/locales';

import { getSimpleSmsChannelList } from '#/api/system/sms/channel';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 短信日志搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.mobilePlaceholder'),
      },
      fieldName: 'mobile',
      label: $t('page.member.user.mobile'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleSmsChannelList,
        clearable: true,
        labelField: 'signature',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsChannel.entity'),
        ]),
        valueField: 'id',
      },
      fieldName: 'channelId',
      label: $t('page.system.smsChannel.entity'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateId'),
        ]),
      },
      fieldName: 'templateId',
      label: $t('page.system.common.templateId'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_SEND_STATUS,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.sendStatus'),
        ]),
      }),
      fieldName: 'sendStatus',
      label: $t('page.system.common.sendStatus'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'sendTime',
      label: $t('page.system.common.sendTime'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_RECEIVE_STATUS,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsLog.receiveStatus'),
        ]),
      }),
      fieldName: 'receiveStatus',
      label: $t('page.system.smsLog.receiveStatus'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'receiveTime',
      label: $t('page.system.smsLog.receiveTime'),
    },
  ];
}

/** 短信日志列表字段 */
export function useGridColumns(): VxeTableGridOptions<SystemSmsLogApi.SmsLogRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.id'),
    },
    {
      field: 'mobile',
      minWidth: 140,
      title: $t('page.member.user.mobile'),
    },
    {
      field: 'templateContent',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.smsLog.body'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_SEND_STATUS },
      },
      field: 'sendStatus',
      minWidth: 120,
      title: $t('page.system.common.sendStatus'),
    },
    {
      field: 'sendTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.sendTime'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_RECEIVE_STATUS },
      },
      field: 'receiveStatus',
      minWidth: 120,
      title: $t('page.system.smsLog.receiveStatus'),
    },
    {
      field: 'receiveTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.smsLog.receiveTime'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_CHANNEL_CODE },
      },
      field: 'channelCode',
      minWidth: 120,
      title: $t('page.system.smsChannel.entity'),
    },
    {
      field: 'templateId',
      minWidth: 120,
      title: $t('page.system.common.templateId'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_TEMPLATE_TYPE },
      },
      field: 'templateType',
      minWidth: 120,
      title: $t('page.system.smsTemplate.type'),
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
      width: 90,
    },
  ];
}
