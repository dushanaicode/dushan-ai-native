import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemMailAccountApi } from '#/api/system/mail/account';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';

function requiredString(message: string) {
  return z.string().min(1, message);
}

/** 新增/修改的表单 */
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
        clearable: true,
        placeholder: $t('page.member.user.emailPlaceholder'),
      },
      fieldName: 'mail',
      label: $t('page.member.user.email'),
      rules: requiredString($t('page.member.user.emailPlaceholder')).email(
        $t('page.member.user.emailInvalid'),
      ),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('authentication.usernameTip'),
      },
      fieldName: 'username',
      label: $t('page.member.user.username'),
      rules: 'required',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.passwordTip'),
      },
      fieldName: 'password',
      label: $t('authentication.password'),
      dependencies: {
        resolve: ({ values }) => ({
          rules: values.id
            ? z.string().optional()
            : requiredString($t('authentication.passwordTip')),
        }),
        triggerFields: ['id'],
      },
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.system.mailAccount.hostPlaceholder'),
      },
      fieldName: 'host',
      label: $t('page.system.mailAccount.host'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        max: 65_535,
        min: 0,
        placeholder: $t('page.system.mailAccount.portPlaceholder'),
      },
      fieldName: 'port',
      label: $t('page.system.mailAccount.port'),
      rules: 'required',
    },
    {
      component: 'Switch',
      fieldName: 'sslEnable',
      label: $t('page.system.mailAccount.ssl'),
      rules: z.boolean().default(true),
    },
    {
      component: 'Switch',
      fieldName: 'starttlsEnable',
      label: $t('page.system.mailAccount.startTls'),
      rules: z.boolean().default(false),
    },
  ];
}

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.emailPlaceholder'),
      },
      fieldName: 'mail',
      label: $t('page.member.user.email'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('authentication.usernameTip'),
      },
      fieldName: 'username',
      label: $t('page.member.user.username'),
    },
  ];
}

/** 列表的字段 */
export function useGridColumns(): VxeTableGridOptions<SystemMailAccountApi.MailAccountRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.id'),
    },
    {
      field: 'mail',
      minWidth: 180,
      title: $t('page.member.user.email'),
    },
    {
      field: 'username',
      minWidth: 140,
      title: $t('page.member.user.username'),
    },
    {
      field: 'host',
      minWidth: 180,
      title: $t('page.system.mailAccount.host'),
    },
    {
      field: 'port',
      minWidth: 110,
      title: $t('page.system.mailAccount.port'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'sslEnable',
      minWidth: 110,
      title: $t('page.system.mailAccount.ssl'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'starttlsEnable',
      minWidth: 140,
      title: $t('page.system.mailAccount.startTls'),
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
      minWidth: 130,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
