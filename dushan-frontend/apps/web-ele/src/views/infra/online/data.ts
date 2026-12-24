import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraOnlineApi } from '#/api/infra/online';

import { $t } from '#/locales';

export const ONLINE_QUERY_PERMISSION = 'infra:online:list';
export const ONLINE_FORCE_LOGOUT_PERMISSION = 'infra:online:force-logout';

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.online.enterIp'),
      },
      fieldName: 'ipaddr',
      label: $t('page.infra.online.ip'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.common.enterUsername'),
      },
      fieldName: 'userName',
      label: $t('page.infra.common.username'),
    },
  ];
}

/** 列表的字段 */
export function useGridColumns(): VxeTableGridOptions<InfraOnlineApi.OnlineInfoRespVO>['columns'] {
  return [
    {
      title: $t('page.infra.online.index'),
      type: 'seq',
      width: 60,
    },
    {
      field: 'tokenId',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.sessionId'),
    },
    {
      field: 'userName',
      minWidth: 120,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.loginName'),
    },
    {
      field: 'deptName',
      minWidth: 120,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.department'),
    },
    {
      field: 'ipaddr',
      minWidth: 140,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.ip'),
    },
    {
      field: 'loginLocation',
      minWidth: 140,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.location'),
    },
    {
      field: 'os',
      minWidth: 140,
      showOverflow: 'tooltip',
      title: $t('page.infra.common.os'),
    },
    {
      field: 'browser',
      minWidth: 120,
      showOverflow: 'tooltip',
      title: $t('page.infra.online.browser'),
    },
    {
      field: 'loginTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.online.loginTime'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 120,
    },
  ];
}
