import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiModelApi } from '#/api/ai/model';
import type { AiProviderApi } from '#/api/ai/provider';
import type { SwitchStatusValue } from '#/constants/status';

import { ElMessage } from 'element-plus';

import { z } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';

export function reportConflict(error: unknown) {
  if (!(error instanceof BusinessError) || error.code !== 1_009_006_002)
    throw error;
  ElMessage.error($t('ai.conflict'));
}
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      fieldName: 'name',
      label: $t('ai.name'),
      componentProps: { clearable: true, maxlength: 64 },
    },
    {
      component: 'Select',
      fieldName: 'status',
      label: $t('ai.status'),
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
    },
  ];
}
function name(): VbenFormSchema {
  return {
    fieldName: 'name',
    label: $t('ai.name'),
    component: 'Input',
    componentProps: { maxlength: 64 },
    rules: z.string().trim().min(1).max(64),
  };
}
export function useKeyFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      fieldName: 'baseUrl',
      label: $t('ai.address'),
      componentProps: { maxlength: 255 },
      rules: z
        .string()
        .url()
        .max(255)
        .refine((value) => {
          const url = URL.parse(value);
          return (
            url &&
            ['http:', 'https:'].includes(url.protocol) &&
            !url.username &&
            !url.password &&
            !url.search &&
            !url.hash
          );
        }, $t('ai.urlRule')),
    },
    {
      component: 'Input',
      fieldName: 'apiKey',
      label: $t('ai.newKey'),
      description: $t('ai.keyRule'),
      formItemClass: '[&_p.absolute]:static!',
      componentProps: {
        type: 'password',
        autocomplete: 'new-password',
        // Password inputs silently remove line breaks before validation.
        onPaste(event: ClipboardEvent) {
          if (
            event.clipboardData &&
            /[\r\n]/.test(event.clipboardData.getData('text/plain'))
          ) {
            event.preventDefault();
            ElMessage.error($t('ai.keyCharacters'));
          }
        },
      },
      rules: z
        .string()
        .max(2048)
        .regex(/^[ -~]+$/, $t('ai.keyCharacters'))
        .refine(
          (value) => !value.startsWith(' ') && !value.endsWith(' '),
          $t('ai.keySpaces'),
        ),
    },
  ];
}
export function useProviderFormSchema(
  protocols: AiProviderApi.ProtocolList,
  editing: boolean,
): VbenFormSchema[] {
  if (editing) return [name()];
  return [
    name(),
    {
      component: 'Input',
      fieldName: 'code',
      label: $t('ai.code'),
      componentProps: { maxlength: 32 },
      rules: z.string().regex(/^[a-z][a-z0-9_]{0,31}$/, $t('ai.codeRule')),
    },
    {
      component: 'Select',
      fieldName: 'protocol',
      label: $t('ai.protocol'),
      componentProps: {
        options: protocols.map((item) => ({
          label: item.name,
          value: item.code,
        })),
      },
      rules: 'selectRequired',
    },
    ...useKeyFormSchema(),
  ];
}
export function useModelFormSchema(editing: boolean): VbenFormSchema[] {
  const schema: VbenFormSchema[] = [name()];
  if (!editing)
    schema.push({
      component: 'Input',
      fieldName: 'remoteName',
      label: $t('ai.remote'),
      componentProps: { maxlength: 128 },
      rules: z.string().trim().min(1).max(128),
    });
  for (const [fieldName, min, max] of [
    ['contextTokens', 4096, 2_097_152],
    ['outputTokens', 64, 8192],
  ] as const) {
    schema.push({
      fieldName,
      component: 'InputNumber',
      componentProps: { min, max, precision: 0, controlsPosition: 'right' },
      label: $t('ai.' + fieldName),
      rules: z.number().int().min(min).max(max),
    });
  }
  return schema;
}
export function useProviderGridColumns(
  change: (
    status: SwitchStatusValue,
    row: AiProviderApi.Provider,
  ) => Promise<boolean>,
): VxeTableGridOptions<AiProviderApi.Provider>['columns'] {
  return [
    {
      field: 'name',
      minWidth: 97,
      title: $t('ai.provider'),
      slots: { default: 'provider' },
    },
    { field: 'code', minWidth: 70, title: $t('ai.code') },
    { field: 'protocol', minWidth: 108, title: $t('ai.protocol') },
    { field: 'baseUrl', minWidth: 99, title: $t('ai.address') },
    {
      field: 'hasKey',
      width: 80,
      title: $t('ai.key'),
      formatter: ({ cellValue }) =>
        $t(cellValue ? 'ai.configured' : 'ai.unset'),
    },
    {
      field: 'status',
      width: 85,
      title: $t('ai.status'),
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['ai:provider:update'], change },
      },
    },
    {
      field: 'operation',
      title: $t('ai.actions'),
      fixed: 'right',
      minWidth: 190,
      slots: { default: 'actions' },
    },
  ];
}
export function useModelGridColumns(
  change: (
    status: SwitchStatusValue,
    row: AiModelApi.Model,
  ) => Promise<boolean>,
): VxeTableGridOptions<AiModelApi.Model>['columns'] {
  return [
    { field: 'id', title: $t('ai.modelId'), minWidth: 88 },
    { field: 'name', title: $t('ai.model'), minWidth: 110 },
    { field: 'remoteName', title: $t('ai.remote'), minWidth: 113 },
    { field: 'contextTokens', title: $t('ai.contextTokens'), minWidth: 110 },
    { field: 'outputTokens', title: $t('ai.outputTokens'), minWidth: 125 },
    {
      field: 'status',
      width: 95,
      title: $t('ai.status'),
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['ai:model:update'], change },
      },
    },
    {
      field: 'operation',
      title: $t('ai.actions'),
      minWidth: 86,
      fixed: 'right',
      slots: { default: 'actions' },
    },
  ];
}
