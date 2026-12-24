import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSmsChannelApi } from '#/api/system/sms/channel';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 新增/修改的表单 */
export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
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
        clearable: true,
        maxlength: 12,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.smsChannel.signature'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'signature',
      label: $t('page.system.smsChannel.signature'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_CHANNEL_CODE,
          'string',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsChannel.code'),
        ]),
      }),
      fieldName: 'code',
      label: $t('page.system.smsChannel.code'),
      rules: 'selectRequired',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.system.smsChannel.enabled'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 128,
        placeholder: $t('page.system.smsChannel.accountPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'apiKey',
      label: $t('page.system.smsChannel.account'),
      dependencies: {
        resolve: ({ values }) => ({
          componentProps: {
            clearable: true,
            maxlength: 128,
            placeholder: values.id
              ? $t('page.system.smsChannel.accountHint')
              : $t('page.system.smsChannel.accountPlaceholder'),
            showWordLimit: true,
          },
          rules: values.id
            ? z.string().optional()
            : z.string().min(1, $t('page.system.smsChannel.accountRequired')),
        }),
        triggerFields: ['id'],
      },
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('page.system.smsChannel.keyPlaceholder'),
      },
      defaultValue: '',
      dependencies: {
        resolve: ({ values }) => ({
          componentProps: {
            placeholder: values.id
              ? $t('page.system.smsChannel.keyHint')
              : $t('page.system.smsChannel.keyPlaceholder'),
          },
          rules: values.id
            ? z.string().optional()
            : z.string().min(1, $t('page.system.smsChannel.keyRequired')),
        }),
        triggerFields: ['id'],
      },
      fieldName: 'apiSecret',
      label: $t('page.system.smsChannel.key'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.system.smsChannel.callbackPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'callbackUrl',
      formItemClass: 'col-span-2',
      label: $t('page.system.smsChannel.callback'),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.remark'),
        ]),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'remark',
      formItemClass: 'col-span-2',
      label: $t('page.system.common.remark'),
    },
  ];
}

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.smsChannel.signature'),
        ]),
      },
      fieldName: 'signature',
      label: $t('page.system.smsChannel.signature'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_CHANNEL_CODE,
          'string',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsChannel.code'),
        ]),
      }),
      fieldName: 'code',
      label: $t('page.system.smsChannel.code'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.member.user.statusPlaceholder'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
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

/** 列表的字段 */
export function useGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: SystemSmsChannelApi.SmsChannelRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemSmsChannelApi.SmsChannelRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.id'),
    },
    {
      field: 'signature',
      minWidth: 140,
      title: $t('page.system.smsChannel.signature'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_CHANNEL_CODE },
      },
      field: 'code',
      minWidth: 150,
      title: $t('page.system.smsChannel.code'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:sms:channel:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'callbackUrl',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.smsChannel.callback'),
    },
    {
      field: 'remark',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.system.common.remark'),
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
      minWidth: 230,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
