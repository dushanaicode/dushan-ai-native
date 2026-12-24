import type { VbenFormSchema } from '#/adapter/form';
import type { PayOrderApi } from '#/api/pay/order';
import type { DescriptionItemSchema } from '#/components';

import { useAccess } from '@vben/access';
import { formatDateTime } from '@vben/utils';

import { z } from '#/adapter/form';
import { formatFen } from '#/api/crm/receivable';
import { getAppPage } from '#/api/pay/app';
import { $t } from '#/locales';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export function validId(value: unknown) {
  return (
    typeof value === 'string' &&
    /^[1-9]\d{0,18}$/.test(value) &&
    (value.length < 19 || value <= '9223372036854775807')
  );
}

export function idRule() {
  return z
    .string({ required_error: $t('pay.invalidId') })
    .refine(validId, $t('pay.invalidId'));
}

export function textRule(max: number) {
  const message = $t('pay.invalidText', [max]);
  return z
    .string({ required_error: message })
    .trim()
    .refine((value) => value.length > 0 && [...value].length <= max, message);
}

export function useAppFilter(): VbenFormSchema[] {
  const { hasAccessByCodes } = useAccess();
  if (!hasAccessByCodes(['pay:app:query'])) return [];
  return [
    {
      component: 'ApiSelect',
      fieldName: 'appId',
      label: $t('pay.appName'),
      componentProps: {
        api: getAppPage,
        params: { page: 1, pageSize: 100 },
        resultField: 'items',
        labelField: 'name',
        valueField: 'id',
        clearable: true,
      },
    },
  ];
}

export function idFilter(fieldName: string): VbenFormSchema {
  return {
    component: 'Input',
    fieldName,
    label: $t(`pay.${fieldName}`),
    componentProps: { clearable: true, inputmode: 'numeric' },
    rules: idRule().or(z.literal('')).nullish(),
    valueFormat: (value) => (value === '' ? undefined : value),
  };
}

export function numberFilter(
  fieldName: string,
  pattern: RegExp,
): VbenFormSchema {
  return {
    component: 'Input',
    fieldName,
    label: $t(`pay.${fieldName}`),
    componentProps: { clearable: true },
    rules: z
      .string()
      .regex(pattern, $t('pay.invalidNumber'))
      .or(z.literal(''))
      .nullish(),
    valueFormat: (value) => (value === '' ? undefined : value),
  };
}

export function timeFilter(): VbenFormSchema {
  return {
    component: 'RangePicker',
    fieldName: 'createTime',
    label: $t('pay.createTime'),
    componentProps: { ...getRangePickerDefaultProps(), clearable: true },
  };
}

export function label(value: boolean | number | string) {
  return $t(`pay.${String(value)}`);
}

export function options<T extends boolean | number | string>(
  values: readonly T[],
) {
  return values.map((value) => ({ label: label(value), value }));
}

export function selectFilter(
  fieldName: string,
  values: readonly (boolean | number | string)[],
): VbenFormSchema {
  return {
    component: 'Select',
    fieldName,
    label: $t(`pay.${fieldName}`),
    componentProps: { clearable: true, options: options(values) },
  };
}

export function money(value: number) {
  if (!Number.isSafeInteger(value) || value < 1 || value > 9_999_999_999)
    throw new RangeError($t('pay.invalidAmount'));
  return formatFen(value);
}

export function time(value: null | string) {
  return value === null ? '—' : formatDateTime(value);
}

export function translated(value: boolean | null | number | string) {
  return value === null ? '—' : label(value);
}

export function describe<T>(
  field: string,
  format?: (value: T) => string,
): DescriptionItemSchema {
  const item = { field, label: $t(`pay.${field}`) };
  return format ? { ...item, content: (data) => format(data[field]) } : item;
}

export function descriptionProps() {
  return {
    bordered: true,
    column: window.matchMedia('(min-width: 640px)').matches ? 2 : 1,
    labelStyle: { width: '126px' },
  };
}

export function actions(width: number) {
  return {
    field: 'actions',
    fixed: window.matchMedia('(min-width: 640px)').matches
      ? ('right' as const)
      : undefined,
    minWidth: width,
    title: $t('pay.actions'),
    slots: { default: 'actions' },
  };
}

export function memberName(nickname: null | string) {
  return nickname === null ? $t('pay.noNickname') : nickname;
}

export function nameWithId(name: string, id: string) {
  return $t('pay.nameWithId', [name, id]);
}

export function memberWithId(nickname: null | string, id: string) {
  return nameWithId(memberName(nickname), id);
}

export function memberColumn() {
  return {
    field: 'memberNickname',
    title: $t('pay.member'),
    minWidth: 138,
    formatter: ({ cellValue }: { cellValue: null | string }) =>
      memberName(cellValue),
  };
}

export function memberDetail(): DescriptionItemSchema {
  return {
    field: 'memberNickname',
    label: $t('pay.member'),
    content: (row) => memberWithId(row.memberNickname, row.memberId),
  };
}

export function appColumn() {
  return { field: 'appName', title: $t('pay.appName'), minWidth: 150 };
}

export function appDetail(): DescriptionItemSchema {
  return {
    field: 'appName',
    label: $t('pay.appName'),
    content: (row) => nameWithId(row.appName, row.appId),
  };
}

// 仅用于区分示例与商城的操作入口，不能按可编辑的应用名称判断。
export const demoAppId = '10600000020001';
export const tradeAppId = '10800000020001';

export function mockAttempt(order: PayOrderApi.Detail) {
  if (
    !import.meta.env.DEV ||
    order.appId !== tradeAppId ||
    order.state !== 'OPEN' ||
    order.reviewRequired ||
    Date.parse(`${order.expiresAt}Z`) <= Date.now()
  )
    return;
  return order.attempts.find(
    (item) =>
      item.seqNo === order.attemptCount &&
      item.product === 'MOCK' &&
      item.state === 'WAITING' &&
      Date.parse(`${item.expiresAt}Z`) > Date.now(),
  );
}
