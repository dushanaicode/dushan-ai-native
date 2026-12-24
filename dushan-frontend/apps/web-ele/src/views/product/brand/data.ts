import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Brand } from '#/api/product/brand';

import { $t } from '#/locales';

import { actions, nameFilter, statusColumn, statusOptions } from '../fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    nameFilter(),
    {
      component: 'Select',
      fieldName: 'status',
      label: $t('product.status'),
      componentProps: { clearable: true, options: statusOptions() },
    },
  ];
}
export function useGridColumns(): VxeTableGridOptions<Brand>['columns'] {
  return [
    {
      field: 'logoUrl',
      title: $t('product.logo'),
      width: 104,
      slots: { default: 'image' },
    },
    { field: 'name', title: $t('product.name'), minWidth: 200 },
    { field: 'sort', title: $t('product.sort'), width: 100 },
    statusColumn(),
    actions(185),
  ];
}
