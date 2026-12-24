import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SpuDetail, SpuRow, Status } from '#/api/product/spu';

import { markRaw } from 'vue';

import { z } from '#/adapter/form';
import { fulfillmentTypes, SaleStatus } from '#/api/product/spu';
import { $t } from '#/locales';

import { actions, nameField, nameFilter, sortField } from '../fields';
import CategorySelect from './modules/category-select.vue';
import Picker from './modules/picker.vue';

export function statusLabel(status: Status) {
  return $t(status === SaleStatus.ON ? 'product.published' : 'product.offline');
}
export function useGridFormSchema(
  can: (...codes: string[]) => boolean,
): VbenFormSchema[] {
  const schema = [nameFilter('keyword')];
  if (can('product:category:query'))
    schema.push({
      fieldName: 'categoryId',
      label: $t('product.categoryName'),
      component: markRaw(CategorySelect),
      componentProps: { editing: false },
    });
  if (can('product:brand:query'))
    schema.push({
      fieldName: 'brandId',
      label: $t('product.brandName'),
      component: markRaw(Picker),
      componentProps: { kind: 'brand' },
    });
  schema.push({
    component: 'Select',
    fieldName: 'status',
    label: $t('product.status'),
    componentProps: {
      clearable: true,
      options: [SaleStatus.ON, SaleStatus.OFF].map((value) => ({
        value,
        label: statusLabel(value),
      })),
    },
  });
  return schema;
}
export function useGridColumns(): VxeTableGridOptions<SpuRow>['columns'] {
  return [
    {
      field: 'coverUrl',
      title: $t('product.cover'),
      width: 72,
      slots: { default: 'cover' },
    },
    { field: 'name', title: $t('product.name'), minWidth: 143 },
    { field: 'categoryName', title: $t('product.categoryName'), minWidth: 112 },
    { field: 'brandName', title: $t('product.brandName'), minWidth: 95 },
    {
      field: 'minPriceFen',
      title: $t('product.priceRange'),
      minWidth: 168,
      slots: { default: 'priceRange' },
    },
    { field: 'skuCount', title: $t('product.skuCount'), width: 74 },
    {
      field: 'totalStock',
      title: $t('product.totalStock'),
      minWidth: 100,
    },
    {
      field: 'reservedStock',
      title: $t('product.reservedStock'),
      minWidth: 100,
    },
    {
      field: 'availableStock',
      title: $t('product.availableStock'),
      minWidth: 128,
      slots: { default: 'stock' },
    },
    {
      field: 'status',
      title: $t('product.status'),
      minWidth: 116,
      slots: { default: 'status' },
    },
    actions(235),
  ];
}
export function useFormSchema(row?: SpuDetail): VbenFormSchema[] {
  return [
    nameField(128),
    {
      fieldName: 'categoryId',
      label: $t('product.categoryName'),
      component: markRaw(CategorySelect),
      componentProps: {
        editing: true,
        initial: row
          ? { id: row.categoryId, name: row.categoryName }
          : undefined,
      },
      rules: z.string({ required_error: $t('product.chooseCategory') }).min(1),
    },
    {
      fieldName: 'brandId',
      label: $t('product.brandName'),
      component: markRaw(Picker),
      componentProps: {
        kind: 'brand',
        enabledOnly: true,
        initial:
          row && row.brandId !== null
            ? { id: row.brandId, name: row.brandName }
            : undefined,
      },
    },
    sortField(),
    {
      component: 'RadioGroup',
      fieldName: 'fulfillmentType',
      label: $t('product.fulfillmentType'),
      componentProps: {
        disabled: row !== undefined && row.reservedStock > 0,
        options: fulfillmentTypes.map((value) => ({
          value,
          label: $t(`product.${value}`),
        })),
      },
      rules: z.enum(fulfillmentTypes, {
        message: $t('product.chooseFulfillment'),
      }),
    },
    {
      component: 'Input',
      fieldName: 'description',
      label: $t('product.description'),
      componentProps: {
        type: 'textarea',
        rows: 3,
        maxlength: 5000,
        showWordLimit: true,
      },
      formItemClass: 'md:col-span-2',
    },
  ];
}
export function useDetailSchema() {
  return [
    'name',
    'id',
    'categoryName',
    'brandName',
    'sort',
    'version',
    'totalStock',
    'skuCount',
    'reservedStock',
    'availableStock',
  ].map((field) => ({ field, label: $t(`product.${field}`) }));
}
