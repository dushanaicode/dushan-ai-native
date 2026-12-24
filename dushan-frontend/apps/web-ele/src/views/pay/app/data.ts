import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayAppApi } from '#/api/pay/app';

import { $t } from '#/locales';

import {
  actions,
  describe,
  selectFilter,
  textRule,
  translated,
} from '../order/fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      fieldName: 'name',
      label: $t('pay.name'),
      componentProps: { clearable: true, maxlength: 64 },
      valueFormat: (value) => (value === '' ? undefined : value),
    },
    selectFilter('status', [1, 0]),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayAppApi.RespVO>['columns'] {
  return [
    { field: 'name', title: $t('pay.name'), minWidth: 178 },
    { field: 'appCode', title: $t('pay.appCode'), minWidth: 148 },
    {
      field: 'status',
      title: $t('pay.status'),
      minWidth: 105,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(260),
  ];
}

export function useDetailSchema() {
  return [
    describe('name'),
    describe('appCode'),
    describe('status', translated),
    describe('id'),
    describe('version'),
  ];
}

export function useFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      fieldName: 'name',
      label: $t('pay.name'),
      rules: textRule(64),
    },
  ];
}
