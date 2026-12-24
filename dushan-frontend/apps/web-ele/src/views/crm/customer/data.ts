import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Contact } from '#/api/crm/contact';
import type {
  Customer,
  CustomerQuery,
  Detail,
  Due,
  Stage,
} from '#/api/crm/customer';
import type { Receivable } from '#/api/crm/receivable';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { useAccess } from '@vben/access';
import { formatDateTime } from '@vben/utils';

import { ElTag, ElText } from 'element-plus';

import { BusinessError } from '#/api/business-error';
import { $t } from '#/locales';

export type Tab = 'money' | 'pending' | Stage;
export type Target =
  | { contact: Contact; kind: 'editContact'; record: Detail }
  | { kind: 'edit' | 'follow' | 'newContact' | 'register'; record: Detail }
  | { kind: 'newLead' };

export function useCrmAccess() {
  const { hasAccessByCodes } = useAccess();
  return (action: string) =>
    hasAccessByCodes(['crm:customer:query']) &&
    (!action.startsWith('receivable:') ||
      hasAccessByCodes(['crm:receivable:query'])) &&
    hasAccessByCodes(['crm:' + action]);
}

// 断网、数据库提交异常或提交后的处理失败，都不能判定写入未发生。
export function needsVerification(error: unknown) {
  return (
    !(error instanceof BusinessError) ||
    [1_012_000, 1_012_002, 1_012_017, 1_012_027].includes(error.code)
  );
}

export function customerFilter(
  tab: Exclude<Tab, 'money'>,
  due: Due,
  name: string,
): CustomerQuery {
  const query: CustomerQuery = tab === 'pending' ? { due } : { stage: tab };
  if (name.trim()) query.name = name.trim();
  return query;
}

export function formSchema(kind: Target['kind']): VbenFormSchema[] {
  const field = (
    fieldName: string,
    key: string,
    maxlength: number,
    optional = false,
  ): VbenFormSchema => ({
    fieldName,
    label: $t(`crm.${key}`),
    component: 'Input',
    componentProps: { maxlength, placeholder: $t(`crm.${key}`) },
    ...(optional ? {} : { rules: 'required' }),
  });
  switch (kind) {
    case 'edit':
    case 'newLead': {
      return [field('name', 'name', 128), field('source', 'source', 64, true)];
    }
    case 'editContact':
    case 'newContact': {
      return [
        field('name', 'contactName', 64),
        field('contactMethod', 'method', 128),
      ];
    }
    case 'follow': {
      return [
        {
          fieldName: 'content',
          label: $t('crm.content'),
          component: 'Textarea',
          componentProps: { rows: 4, maxlength: 1000, showWordLimit: true },
          rules: 'required',
        },
      ];
    }
    case 'register': {
      return [field('title', 'item', 128), field('amount', 'amount', 16)];
    }
  }
}

export function customerColumns(): VxeTableGridOptions<Customer>['columns'] {
  return [
    {
      field: 'name',
      title: $t('crm.name'),
      minWidth: 200,
      slots: { default: 'name' },
    },
    {
      field: 'stage',
      title: $t('crm.stage'),
      width: 130,
      slots: { default: 'stage' },
    },
    {
      field: 'nextFollowDate',
      title: $t('crm.next'),
      minWidth: 210,
      slots: { default: 'next' },
    },
    {
      field: 'source',
      title: $t('crm.source'),
      minWidth: 150,
      showOverflow: 'tooltip',
    },
    {
      field: 'convertedAt',
      title: $t('crm.converted'),
      minWidth: 180,
      formatter: ({ row }) =>
        row.convertedAt === null ? '—' : formatDateTime(row.convertedAt),
    },
    {
      field: 'actions',
      title: $t('crm.actions'),
      fixed: window.matchMedia('(min-width: 640px)').matches
        ? 'right'
        : undefined,
      width: 220,
      slots: { default: 'actions' },
    },
  ];
}
export function receivableColumns(): VxeTableGridOptions<Receivable>['columns'] {
  return [
    {
      field: 'customerName',
      title: $t('crm.customer'),
      minWidth: 180,
      slots: { default: 'name' },
    },
    { field: 'title', title: $t('crm.item'), minWidth: 160 },
    {
      field: 'amountFen',
      title: $t('crm.amount'),
      minWidth: 140,
      align: 'right',
      slots: { default: 'amount' },
    },
    {
      field: 'dueDate',
      title: $t('crm.date'),
      minWidth: 200,
      slots: { default: 'due' },
    },
    {
      field: 'approving',
      title: $t('crm.approvalStatus'),
      minWidth: 270,
      slots: { default: 'approval' },
    },
    {
      field: 'closedAt',
      title: $t('crm.closed'),
      minWidth: 180,
      formatter: ({ row }) =>
        row.closedAt === null ? '—' : formatDateTime(row.closedAt),
    },
    {
      field: 'actions',
      title: $t('crm.actions'),
      fixed: window.matchMedia('(min-width: 640px)').matches
        ? 'right'
        : undefined,
      width: 260,
      slots: { default: 'actions' },
    },
  ];
}

export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { label: $t('crm.name'), field: 'name' },
    {
      label: $t('crm.stage'),
      content: (row) =>
        h(ElTag, { type: row.stage === 'LEAD' ? 'info' : 'success' }, () =>
          $t(row.stage === 'LEAD' ? 'crm.lead' : 'crm.customer'),
        ),
    },
    { label: $t('crm.source'), field: 'source' },
    {
      label: $t('crm.next'),
      content: (row) =>
        h(ElText, { type: row.due === 'overdue' ? 'danger' : '' }, () =>
          row.nextFollowDate === null
            ? $t('crm.unscheduled')
            : row.nextFollowDate,
        ),
    },
    {
      label: $t('crm.converted'),
      hidden: (row) => !row.convertedAt,
      content: (row) => formatDateTime(row.convertedAt),
    },
  ];
}
