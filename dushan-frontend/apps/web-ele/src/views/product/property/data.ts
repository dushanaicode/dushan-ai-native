import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Property } from '#/api/product/property';

import { $t } from '#/locales';

import { actions, nameFilter } from '../fields';

export function useGridFormSchema() {
  return [nameFilter()];
}
export function useGridColumns(): VxeTableGridOptions<Property>['columns'] {
  return [
    { field: 'name', title: $t('product.name'), minWidth: 170 },
    {
      field: 'values',
      title: $t('product.values'),
      minWidth: 285,
      showOverflow: false,
      slots: { default: 'values' },
    },
    actions(185),
  ];
}
