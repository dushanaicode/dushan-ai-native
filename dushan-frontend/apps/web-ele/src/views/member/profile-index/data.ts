import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberProfileIndexApi } from '#/api/member/profile-index';
import type { DescriptionItemSchema } from '#/components';
import type { SwitchStatusValue } from '#/constants/status';

import { h } from 'vue';

import { JsonViewer } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import { z } from '#/adapter/form';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 校验并解析来源配置 JSON 文本，空串返回 undefined，非法 JSON 或非对象返回错误。 */
export function parseSourceConfigText(text: string | undefined): {
  error?: string;
  value: Record<string, unknown> | undefined;
} {
  const trimmed = text?.trim();
  if (!trimmed) {
    return { value: undefined };
  }
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (
      parsed === null ||
      typeof parsed !== 'object' ||
      Array.isArray(parsed)
    ) {
      return {
        error: $t('page.member.profileIndex.sourceObject', [
          '{"field": "point"}',
        ]),
        value: undefined,
      };
    }
    return { value: parsed as Record<string, unknown> };
  } catch {
    return {
      error: $t('page.member.profileIndex.invalidJson'),
      value: undefined,
    };
  }
}

export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 64,
        placeholder: $t('page.member.profileIndex.codePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'code',
      label: $t('page.member.profileIndex.code'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 64,
        placeholder: $t('page.member.profileIndex.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.profileIndex.name'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_PROFILE_INDEX_CATEGORY,
          'string',
        ),
        placeholder: $t('page.member.profileIndex.categoryPlaceholder'),
      }),
      fieldName: 'category',
      label: $t('page.member.profileIndex.category'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_PROFILE_INDEX_DATA_TYPE,
          'string',
        ),
        placeholder: $t('page.member.profileIndex.dataTypePlaceholder'),
      }),
      fieldName: 'dataType',
      label: $t('page.member.profileIndex.dataType'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 32,
        placeholder: $t('page.member.profileIndex.sourceTypePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'sourceType',
      label: $t('page.member.profileIndex.sourceType'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.profileIndex.sourcePlaceholder', [
          '{"table": "member_user"}',
        ]),
        rows: 4,
      },
      fieldName: 'sourceConfigText',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.profileIndex.sourceJson'),
      rules: z
        .string()
        .optional()
        .superRefine((value, ctx) => {
          const { error } = parseSourceConfigText(value);
          if (error) {
            ctx.addIssue({ code: 'custom', message: error });
          }
        }),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.member.profileIndex.descriptionPlaceholder'),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'description',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.profileIndex.description'),
    },
  ];
}

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.profileIndex.codePlaceholder'),
      },
      fieldName: 'code',
      label: $t('page.member.profileIndex.code'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.profileIndex.namePlaceholder'),
      },
      fieldName: 'name',
      label: $t('page.member.profileIndex.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_PROFILE_INDEX_CATEGORY,
          'string',
        ),
        placeholder: $t('page.member.profileIndex.categoryPlaceholder'),
      }),
      fieldName: 'category',
      label: $t('page.member.profileIndex.category'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_PROFILE_INDEX_DATA_TYPE,
          'string',
        ),
        placeholder: $t('page.member.profileIndex.dataTypePlaceholder'),
      }),
      fieldName: 'dataType',
      label: $t('page.member.profileIndex.dataType'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.member.user.statusPlaceholder'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.common.createdAt'),
    },
  ];
}

export function useGridColumns(
  onStatusChange: (
    status: SwitchStatusValue,
    row: MemberProfileIndexApi.ProfileIndexRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberProfileIndexApi.ProfileIndexRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.profileIndex.id') },
    {
      field: 'code',
      minWidth: 140,
      title: $t('page.member.profileIndex.code'),
    },
    {
      field: 'name',
      minWidth: 140,
      title: $t('page.member.profileIndex.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.MEMBER_PROFILE_INDEX_CATEGORY },
      },
      field: 'category',
      minWidth: 110,
      title: $t('page.member.profileIndex.category'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.MEMBER_PROFILE_INDEX_DATA_TYPE },
      },
      field: 'dataType',
      minWidth: 100,
      title: $t('page.member.profileIndex.dataType'),
    },
    {
      field: 'sourceType',
      minWidth: 110,
      title: $t('page.member.profileIndex.sourceType'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['member:profile-index:update'],
          change: onStatusChange,
        },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.member.common.createdAt'),
    },
    {
      field: 'operation',
      fixed: 'right',
      minWidth: 180,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}

export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.member.profileIndex.id') },
    { field: 'code', label: $t('page.member.profileIndex.code') },
    { field: 'name', label: $t('page.member.profileIndex.name') },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.MEMBER_PROFILE_INDEX_CATEGORY,
          value: data.category,
        }),
      field: 'category',
      label: $t('page.member.profileIndex.category'),
    },
    {
      content: (data) =>
        h(DictTag, {
          type: DICT_TYPE.MEMBER_PROFILE_INDEX_DATA_TYPE,
          value: data.dataType,
        }),
      field: 'dataType',
      label: $t('page.member.profileIndex.dataType'),
    },
    { field: 'sourceType', label: $t('page.member.profileIndex.sourceType') },
    {
      content: (data) =>
        h(DictTag, { type: DICT_TYPE.COMMON_STATUS, value: data.status }),
      field: 'status',
      label: $t('page.member.user.status'),
    },
    {
      content: (data) => formatDateTime(data.createTime) as string,
      field: 'createTime',
      label: $t('page.member.common.createdAt'),
    },
    {
      content: (data) =>
        data.sourceConfig
          ? h(JsonViewer, { previewMode: true, value: data.sourceConfig })
          : '-',
      field: 'sourceConfig',
      label: $t('page.member.profileIndex.sourceConfig'),
      span: 2,
    },
    {
      content: (data) => data.description ?? '-',
      field: 'description',
      label: $t('page.member.profileIndex.description'),
      span: 2,
    },
  ];
}
