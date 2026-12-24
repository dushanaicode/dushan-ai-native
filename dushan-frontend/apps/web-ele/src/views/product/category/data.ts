import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Category } from '#/api/product/category';

import { $t } from '#/locales';

import { actions, statusColumn } from '../fields';

export function useGridColumns(): VxeTableGridOptions<Category>['columns'] {
  return [
    { field: 'name', treeNode: true, title: $t('product.name'), minWidth: 220 },
    {
      field: 'imageUrl',
      title: $t('product.image'),
      width: 108,
      slots: { default: 'image' },
    },
    { field: 'sort', title: $t('product.sort'), width: 100 },
    statusColumn(),
    actions(275),
  ];
}
