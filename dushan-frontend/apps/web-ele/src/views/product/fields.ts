import type { VbenFormSchema } from '#/adapter/form';

import { z } from '#/adapter/form';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';

export function nameField(max: number): VbenFormSchema {
  const message = $t('product.nameRule', [max]);
  return {
    component: 'Input',
    fieldName: 'name',
    label: $t('product.name'),
    rules: z
      .string({ required_error: message })
      .trim()
      .refine((value) => value.length > 0 && [...value].length <= max, message),
  };
}
export function sortField(): VbenFormSchema {
  return {
    component: 'InputNumber',
    fieldName: 'sort',
    label: $t('product.sort'),
    defaultValue: 0,
    rules: z.number().int().min(0).max(2_147_483_647),
  };
}
export function nameFilter(fieldName = 'name'): VbenFormSchema {
  return {
    component: 'Input',
    fieldName,
    label: $t(`product.${fieldName}`),
    componentProps: {
      clearable: true,
      maxlength: fieldName === 'name' ? 64 : 128,
    },
    valueFormat: (value) => (value === '' ? undefined : value),
  };
}
export function statusOptions() {
  return [
    { value: SwitchStatus.ENABLED, label: $t('product.enabled') },
    { value: SwitchStatus.DISABLED, label: $t('product.disabled') },
  ];
}
export function statusColumn() {
  return {
    field: 'status',
    title: $t('product.status'),
    minWidth: 112,
    formatter: ({ cellValue }: { cellValue: number }) =>
      $t(
        cellValue === SwitchStatus.ENABLED
          ? 'product.enabled'
          : 'product.disabled',
      ),
  };
}
export function actions(minWidth: number) {
  return {
    field: 'actions',
    title: $t('product.actions'),
    minWidth,
    fixed: window.matchMedia('(min-width: 768px)').matches
      ? ('right' as const)
      : undefined,
    slots: { default: 'actions' },
  };
}
