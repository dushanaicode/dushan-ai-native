import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemMailTemplateApi } from '#/api/system/mail/template';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSimpleMailAccountList } from '#/api/system/mail/account';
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
        maxlength: 50,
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
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 50,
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
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMailAccountList,
        clearable: true,
        labelField: 'mail',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.mailAccount.entity'),
        ]),
        valueField: 'id',
      },
      fieldName: 'accountId',
      label: $t('page.system.mailAccount.entity'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 50,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailTemplate.sender'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'nickname',
      label: $t('page.system.mailTemplate.sender'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 100,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailTemplate.subject'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'title',
      label: $t('page.system.mailTemplate.subject'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        placeholder: $t('page.system.mailTemplate.paramsPlaceholder'),
        rows: 3,
      },
      fieldName: 'params',
      label: $t('page.system.mailLog.params'),
    },
    {
      component: 'RichTextarea',
      componentProps: {
        minHeight: 260,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailTemplate.body'),
        ]),
      },
      fieldName: 'content',
      formItemClass: 'col-span-2',
      label: $t('page.system.mailTemplate.body'),
      rules: 'required',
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
      label: $t('page.system.common.remark'),
    },
  ];
}

/** 发送邮件表单 */
export function useSendMailFormSchema(): VbenFormSchema[] {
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
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.system.mailTemplate.toPlaceholder'),
        rows: 3,
      },
      fieldName: 'toMails',
      formItemClass: 'col-span-2',
      label: $t('page.system.mailLog.to'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.system.mailTemplate.ccPlaceholder'),
        rows: 2,
      },
      fieldName: 'ccMails',
      formItemClass: 'col-span-2',
      label: $t('page.system.mailLog.cc'),
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.system.mailTemplate.bccPlaceholder'),
        rows: 2,
      },
      fieldName: 'bccMails',
      formItemClass: 'col-span-2',
      label: $t('page.system.mailLog.bcc'),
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
          $t('page.system.common.templateName'),
        ]),
      },
      fieldName: 'name',
      label: $t('page.system.common.templateName'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMailAccountList,
        clearable: true,
        labelField: 'mail',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.mailAccount.entity'),
        ]),
        valueField: 'id',
      },
      fieldName: 'accountId',
      label: $t('page.system.mailAccount.entity'),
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
  getAccountMail?: (accountId: string) => string | undefined,
  onStatusChange?: (
    newStatus: number,
    row: SystemMailTemplateApi.MailTemplateRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemMailTemplateApi.MailTemplateRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.id'),
    },
    {
      field: 'code',
      minWidth: 150,
      title: $t('page.system.common.templateCode'),
    },
    {
      field: 'name',
      minWidth: 160,
      title: $t('page.system.common.templateName'),
    },
    {
      field: 'title',
      minWidth: 220,
      title: $t('page.system.mailTemplate.subject'),
    },
    {
      field: 'accountId',
      formatter: ({ cellValue }) => getAccountMail?.(cellValue) ?? '-',
      minWidth: 180,
      title: $t('page.system.mailAccount.entity'),
    },
    {
      field: 'nickname',
      minWidth: 140,
      title: $t('page.system.mailTemplate.sender'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['system:mail:template:update'],
          change: onStatusChange,
        },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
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
