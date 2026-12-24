import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemAreaApi } from '#/api/system/area';

import { $t } from '@vben/locales';

import { BusinessError } from '#/api/business-error';

/** 后端 IpErrorCodes.NOT_INITIALIZED，表示地区与 IP 资源未启用或已关闭。 */
export const IP_RESOURCE_NOT_INITIALIZED_CODE = 1_003_002;

export function isIpNotInitializedError(error: unknown): boolean {
  return (
    error instanceof BusinessError &&
    error.code === IP_RESOURCE_NOT_INITIALIZED_CODE
  );
}

/** IP 查询表单 */
export function useFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.system.area.ipPlaceholder'),
      },
      fieldName: 'ip',
      label: $t('page.system.area.ip'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.system.area.result'),
        readonly: true,
      },
      fieldName: 'result',
      label: $t('page.system.area.address'),
    },
  ];
}

/** 地区树表字段 */
export function useGridColumns(): VxeTableGridOptions<SystemAreaApi.AreaNodeRespVO>['columns'] {
  return [
    {
      align: 'left',
      field: 'id',
      fixed: 'left',
      minWidth: 140,
      title: $t('page.system.area.code'),
      treeNode: true,
    },
    {
      align: 'left',
      field: 'name',
      minWidth: 220,
      title: $t('page.system.area.name'),
    },
  ];
}
