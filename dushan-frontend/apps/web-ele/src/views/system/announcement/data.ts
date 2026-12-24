import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemAnnouncementApi } from '#/api/system/announcement';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { ANNOUNCEMENT_STATUS_DRAFT } from '#/api/system/announcement';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function requiredString(message: string) {
  return z.string().min(1, message);
}

export function parseAnnouncementTime(value: unknown): null | number {
  if (typeof value !== 'string' || !value.trim()) {
    return null;
  }
  const trimmed = value.trim();
  const normalized =
    /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(trimmed)
      ? `${trimmed.replace(' ', 'T')}Z`
      : trimmed;
  const timestamp = Date.parse(normalized);
  return Number.isNaN(timestamp) ? null : timestamp;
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
        maxlength: 100,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.announcement.name'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'title',
      formItemClass: 'col-span-2',
      label: $t('page.system.announcement.name'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_ANNOUNCEMENT_CATEGORY,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.category'),
        ]),
      }),
      fieldName: 'category',
      label: $t('page.system.announcement.category'),
      rules: 'selectRequired',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_ANNOUNCEMENT_VISIBLE_SCOPE,
          'number',
        ),
      }),
      defaultValue: 2,
      fieldName: 'visibleScope',
      label: $t('page.system.announcement.visibility'),
      rules: z.number().default(2),
    },
    {
      component: 'Select',
      componentProps: () => ({
        disabled: true,
        options: dictionary
          .getDictOptions(DICT_TYPE.SYSTEM_ANNOUNCEMENT_STATUS, 'number')
          .filter((option) => option.value === ANNOUNCEMENT_STATUS_DRAFT),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.status'),
        ]),
      }),
      defaultValue: ANNOUNCEMENT_STATUS_DRAFT,
      fieldName: 'status',
      label: $t('page.system.announcement.status'),
      rules: z
        .literal(ANNOUNCEMENT_STATUS_DRAFT)
        .default(ANNOUNCEMENT_STATUS_DRAFT),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
      }),
      fieldName: 'isTop',
      label: $t('page.system.announcement.pinned'),
      rules: z.boolean().default(false),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.sort'),
        ]),
      },
      fieldName: 'sort',
      label: $t('page.system.common.sort'),
      rules: z.number().default(0),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.publisher'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'publisher',
      label: $t('page.system.common.publisher'),
      rules: 'required',
    },
    {
      component: 'DatePicker',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.publishTime'),
        ]),
        type: 'datetime',
        valueFormat: 'YYYY-MM-DD HH:mm:ss',
      },
      fieldName: 'publishTime',
      label: $t('page.system.announcement.publishTime'),
    },
    {
      component: 'DatePicker',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.expireTime'),
        ]),
        type: 'datetime',
        valueFormat: 'YYYY-MM-DD HH:mm:ss',
      },
      dependencies: {
        rules: (values) =>
          z
            .string()
            .nullable()
            .optional()
            .refine((value) => {
              const publishTime = parseAnnouncementTime(values.publishTime);
              const expireTime = parseAnnouncementTime(value);
              return (
                publishTime === null ||
                expireTime === null ||
                expireTime > publishTime
              );
            }, $t('page.system.announcement.expiryAfterPublish')),
        triggerFields: ['publishTime', 'expireTime'],
      },
      fieldName: 'expireTime',
      label: $t('page.system.common.expireTime'),
    },
    {
      component: 'RichTextarea',
      componentProps: {
        imageDirectory: 'announcement',
        minHeight: 280,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.announcement.content'),
        ]),
      },
      fieldName: 'content',
      formItemClass: 'col-span-2',
      label: $t('page.system.announcement.content'),
      rules: requiredString(
        $t('ui.formRules.required', [$t('page.system.announcement.content')]),
      ),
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
        placeholder: $t('ui.formRules.required', [
          $t('page.system.announcement.name'),
        ]),
      },
      fieldName: 'title',
      label: $t('page.system.announcement.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_ANNOUNCEMENT_CATEGORY,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.category'),
        ]),
      }),
      fieldName: 'category',
      label: $t('page.system.announcement.category'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_ANNOUNCEMENT_VISIBLE_SCOPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.visibility'),
        ]),
      }),
      fieldName: 'visibleScope',
      label: $t('page.system.announcement.visibility'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_ANNOUNCEMENT_STATUS,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.status'),
        ]),
      }),
      fieldName: 'status',
      label: $t('page.system.announcement.status'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.announcement.pinned'),
        ]),
      }),
      fieldName: 'isTop',
      label: $t('page.system.announcement.pinned'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.system.common.createTime'),
    },
  ];
}

export function useGridColumns(): VxeTableGridOptions<SystemAnnouncementApi.AnnouncementRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.announcement.id'),
    },
    {
      field: 'title',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.announcement.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_ANNOUNCEMENT_CATEGORY },
      },
      field: 'category',
      minWidth: 130,
      title: $t('page.system.announcement.category'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_ANNOUNCEMENT_VISIBLE_SCOPE },
      },
      field: 'visibleScope',
      minWidth: 110,
      title: $t('page.system.announcement.visibility'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_ANNOUNCEMENT_STATUS },
      },
      field: 'status',
      minWidth: 110,
      title: $t('page.system.announcement.status'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'isTop',
      minWidth: 100,
      title: $t('page.system.announcement.pinned'),
    },
    {
      field: 'sort',
      minWidth: 80,
      title: $t('page.system.common.sort'),
    },
    {
      field: 'publisher',
      minWidth: 120,
      title: $t('page.system.common.publisher'),
    },
    {
      field: 'publishTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.announcement.publishTime'),
    },
    {
      field: 'expireTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.expireTime'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 230,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
