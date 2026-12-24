import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';

import { useAccess } from '@vben/access';
import { $t } from '@vben/locales';

import { getSimpleMailAccountList } from '#/api/system/mail/account';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 邮件日志搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  const { hasAccessByCodes, hasAccessByRoles } = useAccess();
  const canQueryMailAccounts =
    hasAccessByRoles(['super_admin']) &&
    hasAccessByCodes(['system:mail:account:query']);
  return [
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
          DICT_TYPE.SYSTEM_MAIL_SEND_STATUS,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.sendStatus'),
        ]),
      }),
      fieldName: 'sendStatus',
      label: $t('page.system.common.sendStatus'),
    },
    ...(canQueryMailAccounts
      ? [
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
        ]
      : []),
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.templateCode'),
        ]),
      },
      fieldName: 'templateCode',
      label: $t('page.system.common.templateCode'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailLog.templateTitle'),
        ]),
      },
      fieldName: 'templateTitle',
      label: $t('page.system.mailLog.templateTitle'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailLog.from'),
        ]),
      },
      fieldName: 'fromMail',
      label: $t('page.system.mailLog.from'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailLog.to'),
        ]),
      },
      fieldName: 'toMail',
      label: $t('page.system.mailLog.to'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.mailLog.username'),
        ]),
      },
      fieldName: 'accountUsername',
      label: $t('page.system.mailLog.username'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.userId'),
        ]),
      },
      fieldName: 'userId',
      label: $t('page.system.common.userId'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.userType'),
        ]),
      }),
      fieldName: 'userType',
      label: $t('page.system.common.userType'),
    },
  ];
}

/** 邮件日志列表字段 */
export function useGridColumns(): VxeTableGridOptions['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.logId'),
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
        props: { type: DICT_TYPE.SYSTEM_MAIL_SEND_STATUS },
      },
      field: 'sendStatus',
      minWidth: 120,
      title: $t('page.system.common.sendStatus'),
    },
    {
      field: 'toMail',
      minWidth: 200,
      showOverflow: 'tooltip',
      title: $t('page.system.mailLog.to'),
    },
    {
      field: 'fromMail',
      minWidth: 200,
      showOverflow: 'tooltip',
      title: $t('page.system.mailLog.from'),
    },
    {
      field: 'templateTitle',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.mailLog.templateTitle'),
    },
    {
      field: 'templateCode',
      minWidth: 160,
      showOverflow: 'tooltip',
      title: $t('page.system.common.templateCode'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.USER_TYPE },
      },
      field: 'userType',
      minWidth: 120,
      title: $t('page.system.common.userType'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
      width: 90,
    },
  ];
}
