import type { Ref } from 'vue';

import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayAppApi } from '#/api/pay/app';
import type { PayChannelApi } from '#/api/pay/channel';
import type { Product } from '#/api/pay/types';

import { z } from '#/adapter/form';
import { $t } from '#/locales';

import {
  actions,
  appColumn,
  appDetail,
  describe,
  options,
  selectFilter,
  translated,
  useAppFilter,
} from '../order/fields';

export function useGridFormSchema(products: Ref<Product[]>): VbenFormSchema[] {
  return [
    ...useAppFilter(),
    {
      component: 'Select',
      fieldName: 'product',
      label: $t('pay.product'),
      componentProps: () => ({
        clearable: true,
        options: options(products.value),
      }),
    },
    selectFilter('status', [1, 0]),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayChannelApi.RespVO>['columns'] {
  return [
    appColumn(),
    {
      field: 'product',
      title: $t('pay.product'),
      minWidth: 178,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'status',
      title: $t('pay.status'),
      minWidth: 105,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'bindingValid',
      title: $t('pay.bindingValid'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'merchantMask', title: $t('pay.merchantMask'), minWidth: 178 },
    { field: 'gatewayAppMask', title: $t('pay.gatewayAppMask'), minWidth: 178 },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(290),
  ];
}

export function useDetailSchema() {
  return [
    describe('product', translated),
    describe('status', translated),
    describe('bindingValid', translated),
    describe('merchantMask'),
    describe('gatewayAppMask'),
    appDetail(),
    describe('id'),
    describe('version'),
  ];
}

export function useFormSchema(
  products: Product[],
  apps: PayAppApi.RespVO[],
  editing: boolean,
): VbenFormSchema[] {
  const alias: VbenFormSchema = {
    component: 'Input',
    fieldName: 'credentialRef',
    label: $t('pay.credentialRef'),
    componentProps: { autocomplete: 'off' },
    rules: z
      .string({ required_error: $t('pay.invalidAlias') })
      .regex(/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/, $t('pay.invalidAlias')),
  };
  if (editing) return [alias];
  return [
    {
      component: 'Select',
      fieldName: 'appId',
      label: $t('pay.appId'),
      componentProps: {
        options: apps.map((app) => ({
          label: app.name + ' · ' + app.id,
          value: app.id,
        })),
      },
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      fieldName: 'product',
      label: $t('pay.product'),
      componentProps: { options: options(products) },
      rules: 'selectRequired',
    },
    alias,
  ];
}
