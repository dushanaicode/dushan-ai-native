import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { ApprovalRow } from '#/api/bpm';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { formatDateTime } from '@vben/utils';

import { z } from '#/adapter/form';
import { entryNumber } from '#/api/bpm';
import { formatFen } from '#/api/crm/receivable';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';

export type ListKind = 'cc' | 'done' | 'mine' | 'todo';

export function employeeName(name: null | string, id: string) {
  return name === null ? $t('bpm.hidden', [id]) : name;
}

export function useGridFormSchema(kind: ListKind): VbenFormSchema[] {
  const dictionary = useDictionary();
  const fields: VbenFormSchema[] = [
    {
      component: 'Input',
      fieldName: 'entryNo',
      label: $t('bpm.entryNo'),
      componentProps: { clearable: true, placeholder: $t('bpm.entryHint') },
      rules: z
        .string()
        .regex(entryNumber, $t('bpm.invalidNumber'))
        .or(z.literal(''))
        .nullish(),
      valueFormat: (value) => (value === '' ? undefined : value),
    },
  ];
  if (kind === 'done' || kind === 'mine') {
    const done = kind === 'done';
    fields.push({
      component: 'Select',
      valueFormat: (value) => (value === '' ? undefined : value),
      fieldName: done ? 'taskStatus' : 'status',
      label: done ? $t('bpm.decision') : $t('bpm.status'),
      componentProps: () => ({
        clearable: true,
        options: done
          ? dictionary
              .getDictOptions(DICT_TYPE.BPM_TASK_STATUS, 'string')
              .filter(
                (item) =>
                  item.value === 'APPROVED' || item.value === 'REJECTED',
              )
          : dictionary.getDictOptions(DICT_TYPE.BPM_INSTANCE_STATUS, 'string'),
      }),
    });
  }
  return fields;
}

export function useGridColumns(
  kind: ListKind,
): VxeTableGridOptions<ApprovalRow>['columns'] {
  const columns: NonNullable<VxeTableGridOptions<ApprovalRow>['columns']> = [
    {
      field: 'entryNo',
      title: $t('bpm.entryNo'),
      minWidth: 155,
      showOverflow: 'tooltip',
    },
    {
      field: 'customerName',
      title: $t('bpm.customer'),
      minWidth: 150,
      showOverflow: 'tooltip',
    },
    {
      field: 'title',
      title: $t('bpm.title'),
      minWidth: 156,
      showOverflow: 'tooltip',
    },
    {
      field: 'amountFen',
      title: $t('bpm.amount'),
      minWidth: 132,
      align: 'right',
      formatter: ({ row }) => `¥${formatFen(row.amountFen)}`,
    },
  ];
  if (kind === 'mine') {
    columns.unshift({
      field: 'instanceId',
      title: $t('bpm.instanceId'),
      minWidth: 190,
    });
  } else {
    columns.push({
      field: 'starterName',
      title: $t('bpm.starter'),
      minWidth: 130,
      formatter: ({ row }) => employeeName(row.starterName, row.starterId),
    });
  }
  if (kind === 'todo') {
    columns.push({ field: 'dueDate', title: $t('bpm.dueDate'), minWidth: 122 });
  }
  if (kind === 'todo' || kind === 'mine') {
    columns.push({
      field: 'currentStep',
      title: $t('bpm.currentStep'),
      minWidth: 145,
      formatter: ({ row }) =>
        row.currentStep === null ? '—' : $t(`bpm.step${row.currentStep}`),
    });
  }
  if (kind === 'done') {
    columns.push(
      {
        field: 'taskStatus',
        title: $t('bpm.decision'),
        minWidth: 136,
        cellRender: {
          name: 'CellDict',
          props: { type: DICT_TYPE.BPM_TASK_STATUS },
        },
      },
      {
        field: 'opinion',
        title: $t('bpm.opinion'),
        minWidth: 155,
        showOverflow: 'tooltip',
      },
    );
  }
  if (kind !== 'todo') {
    columns.push({
      field: 'status',
      title: $t('bpm.status'),
      minWidth: 148,
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.BPM_INSTANCE_STATUS },
      },
    });
  }
  const times = {
    cc: ['copiedAt'],
    done: ['handledAt'],
    mine: ['startedAt', 'finishedAt'],
    todo: ['assignedAt'],
  };
  for (const field of times[kind]) {
    columns.push({
      field,
      title: $t(`bpm.${field}`),
      minWidth: 180,
      formatter: ({ cellValue }) =>
        cellValue === null ? '—' : formatDateTime(cellValue),
    });
  }
  columns.push({
    field: 'actions',
    fixed: 'right',
    slots: { default: 'actions' },
    minWidth: 115,
    align: 'center',
    title: $t('bpm.actions'),
  });
  return columns;
}

export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    {
      label: $t('bpm.instanceId'),
      content: (row) =>
        `#${row.instanceId} · ${$t('bpm.version', [row.ruleVersion])}`,
    },
    {
      label: $t('bpm.status'),
      content: (row) =>
        h(DictTag, { type: DICT_TYPE.BPM_INSTANCE_STATUS, value: row.status }),
    },
    {
      label: $t('bpm.starter'),
      content: (row) => employeeName(row.starterName, row.starterId),
    },
    {
      label: $t('bpm.startedAt'),
      content: (row) => formatDateTime(row.startedAt),
    },
    { label: $t('bpm.entryNo'), field: 'entryNo' },
    { label: $t('bpm.customer'), field: 'customerName' },
    { label: $t('bpm.title'), field: 'title', span: 2 },
    {
      label: $t('bpm.amount'),
      content: (row) => `¥${formatFen(row.amountFen)}`,
    },
    { label: $t('bpm.dueDate'), field: 'dueDate' },
    {
      label: $t('bpm.threshold'),
      content: (row) =>
        row.thresholdFen === null
          ? $t('bpm.single')
          : $t(row.needsSecond ? 'bpm.above' : 'bpm.below', [
              formatFen(row.thresholdFen),
            ]),
    },
    {
      label: $t('bpm.copiedAt'),
      hidden: (row) => row.copiedAt === null,
      content: (row) => formatDateTime(row.copiedAt),
    },
  ];
}
