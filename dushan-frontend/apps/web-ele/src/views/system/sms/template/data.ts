import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSmsTemplateApi } from '#/api/system/sms/template';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSimpleSmsChannelList } from '#/api/system/sms/channel';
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
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_TEMPLATE_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsTemplate.type'),
        ]),
      }),
      fieldName: 'type',
      label: $t('page.system.smsTemplate.type'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 63,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateCode'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'code',
      label: $t('page.system.common.templateCode'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 63,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateName'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.common.templateName'),
      rules: 'required',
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
      rules: 'selectRequired',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.system.common.enabled'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 63,
        placeholder: $t('page.system.smsTemplate.apiIdPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'apiTemplateId',
      formItemClass: 'col-span-2',
      label: $t('page.system.smsLog.apiTemplateId'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateContent'),
        ]),
        rows: 4,
        showWordLimit: true,
      },
      fieldName: 'content',
      formItemClass: 'col-span-2',
      label: $t('page.system.common.templateContent'),
      rules: 'required',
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

/** 发送短信表单 */
export function useSendSmsFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Textarea',
      componentProps: {
        disabled: true,
        rows: 4,
      },
      fieldName: 'content',
      formItemClass: 'col-span-2',
      label: $t('page.system.common.templateContent'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('authentication.mobile')]),
      },
      fieldName: 'mobile',
      formItemClass: 'col-span-2',
      label: $t('authentication.mobile'),
      rules: z
        .string()
        .min(1, $t('ui.formRules.required', [$t('authentication.mobile')]))
        .regex(/^1[3-9]\d{9}$/, $t('page.system.smsTemplate.invalidMobile')),
    },
  ];
}

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_SMS_TEMPLATE_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsTemplate.type'),
        ]),
      }),
      fieldName: 'type',
      label: $t('page.system.smsTemplate.type'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.enabled'),
        ]),
      }),
      fieldName: 'status',
      label: $t('page.system.common.enabled'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateCode'),
        ]),
      },
      fieldName: 'code',
      label: $t('page.system.common.templateCode'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateContent'),
        ]),
      },
      fieldName: 'content',
      label: $t('page.system.common.templateContent'),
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
    row: SystemSmsTemplateApi.SmsTemplateRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemSmsTemplateApi.SmsTemplateRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.id'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_SMS_TEMPLATE_TYPE },
      },
      field: 'type',
      minWidth: 120,
      title: $t('page.system.smsTemplate.type'),
    },
    {
      field: 'code',
      minWidth: 150,
      showOverflow: 'tooltip',
      title: $t('page.system.common.templateCode'),
    },
    {
      field: 'name',
      minWidth: 150,
      showOverflow: 'tooltip',
      title: $t('page.system.common.templateName'),
    },
    {
      field: 'content',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.common.templateContent'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:sms:template:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.COMMON_BUILTIN_TYPE },
      },
      field: 'builtin',
      minWidth: 110,
      title: $t('page.system.common.builtin'),
    },
    {
      field: 'apiTemplateId',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.system.smsLog.apiTemplateId'),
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
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 210,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
