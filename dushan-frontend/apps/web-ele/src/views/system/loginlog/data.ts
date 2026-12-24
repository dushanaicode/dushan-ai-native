import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 登录日志搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('authentication.usernameTip'),
      },
      fieldName: 'username',
      label: $t('page.member.user.username'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.loginLog.address'),
        ]),
      },
      fieldName: 'userIp',
      label: $t('page.system.loginLog.address'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_LOGIN_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.member.user.batchAction'),
        ]),
      }),
      fieldName: 'logType',
      label: $t('page.member.user.batchAction'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_LOGIN_RESULT,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.loginLog.result'),
        ]),
      }),
      fieldName: 'result',
      label: $t('page.system.loginLog.result'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.user.loginDate'),
    },
  ];
}

/** 登录日志列表字段 */
export function useGridColumns(): VxeTableGridOptions['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.logId'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_LOGIN_TYPE },
      },
      field: 'logType',
      minWidth: 120,
      title: $t('page.member.user.batchAction'),
    },
    {
      field: 'username',
      minWidth: 160,
      title: $t('page.member.user.username'),
    },
    {
      field: 'userIp',
      minWidth: 160,
      title: $t('page.system.loginLog.address'),
    },
    {
      field: 'userAgent',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.common.browser'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_LOGIN_RESULT },
      },
      field: 'result',
      minWidth: 120,
      title: $t('page.system.loginLog.result'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.loginLog.date'),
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

/** 登录日志详情字段 */
export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    {
      field: 'id',
      label: $t('page.system.common.logId'),
    },
    {
      field: 'traceId',
      label: $t('page.system.common.trace'),
    },
    {
      field: 'userId',
      label: $t('page.system.common.userId'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.USER_TYPE,
          value: data?.userType,
        }),
      field: 'userType',
      label: $t('page.system.common.userType'),
    },
    {
      field: 'username',
      label: $t('page.member.user.username'),
    },
    {
      field: 'userIp',
      label: $t('page.system.loginLog.address'),
    },
    {
      contentStyle: {
        wordBreak: 'break-all',
      },
      field: 'userAgent',
      label: $t('page.system.common.browser'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.SYSTEM_LOGIN_TYPE,
          value: data?.logType,
        }),
      field: 'logType',
      label: $t('page.member.user.batchAction'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.SYSTEM_LOGIN_RESULT,
          value: data?.result,
        }),
      field: 'result',
      label: $t('page.system.loginLog.result'),
    },
    {
      content: (data) => {
        const time = data?.createTime;
        return time ? (formatDateTime(time) as string) : '';
      },
      field: 'createTime',
      label: $t('page.system.loginLog.date'),
    },
  ];
}
