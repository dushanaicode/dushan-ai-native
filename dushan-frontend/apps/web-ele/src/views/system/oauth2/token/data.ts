import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemOAuth2TokenApi } from '#/api/system/oauth2/token';

import { $t } from '@vben/locales';

import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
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
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.clientId'),
        ]),
      },
      fieldName: 'clientId',
      label: $t('page.system.common.clientId'),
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
export function useGridColumns(): VxeTableGridOptions<SystemOAuth2TokenApi.OAuth2AccessTokenRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.system.common.id'),
    },
    {
      field: 'familyId',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.oauth2.family'),
    },
    {
      field: 'refreshTokenId',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.oauth2.refreshId'),
    },
    {
      field: 'userId',
      minWidth: 110,
      title: $t('page.system.common.userId'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.USER_TYPE },
      },
      field: 'userType',
      minWidth: 110,
      title: $t('page.system.common.userType'),
    },
    {
      field: 'clientId',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.system.common.clientId'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'revoked',
      minWidth: 90,
      title: $t('page.system.oauth2.revoked'),
    },
    {
      field: 'expiresTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.expireTime'),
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
      minWidth: 90,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
