import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberLevelApi } from '#/api/member/level';
import type { SwitchStatusValue } from '#/constants/status';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { createFilePorts } from '#/services/file/ports';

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
        placeholder: $t('page.member.level.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.level.name'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('page.member.level.numberPlaceholder'),
        precision: 0,
      },
      fieldName: 'level',
      label: $t('page.member.level.number'),
      rules: z
        .number({ message: $t('page.member.level.numberPlaceholder') })
        .int()
        .min(1, $t('page.member.level.numberPositive')),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('page.member.level.experiencePlaceholder'),
        precision: 0,
      },
      fieldName: 'experience',
      label: $t('page.member.level.experience'),
      rules: z
        .number({ message: $t('page.member.level.experienceRequired') })
        .int()
        .min(1, $t('page.member.level.experiencePositive')),
    },
    {
      component: 'InputNumber',
      componentProps: {
        max: 100,
        min: 0,
        placeholder: $t('page.member.level.discountPlaceholder'),
        precision: 0,
      },
      fieldName: 'discountPercent',
      label: $t('page.member.level.discountPercent'),
      rules: z
        .number({ message: $t('page.member.level.discountRequired') })
        .int()
        .min(0, $t('page.member.level.discountMin'))
        .max(100, $t('page.member.level.discountMax'))
        .default(100),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'ImageUpload',
      componentProps: {
        accept: 'image/png,image/jpeg,image/gif,image/webp',
        helpText: $t('page.member.level.iconHelp'),
        maxNumber: 1,
        maxSize: 2,
        ports: createFilePorts('public-image'),
      },
      fieldName: 'icon',
      label: $t('page.member.level.icon'),
    },
    {
      component: 'ImageUpload',
      componentProps: {
        accept: 'image/png,image/jpeg,image/gif,image/webp',
        helpText: $t('page.member.level.backgroundHelp'),
        maxNumber: 1,
        maxSize: 2,
        ports: createFilePorts('public-image'),
      },
      fieldName: 'backgroundUrl',
      label: $t('page.member.level.background'),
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
        placeholder: $t('page.member.level.namePlaceholder'),
      },
      fieldName: 'name',
      label: $t('page.member.level.name'),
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
  ];
}

export function useGridColumns(
  onStatusChange: (
    status: SwitchStatusValue,
    row: MemberLevelApi.LevelRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberLevelApi.LevelRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.level.id') },
    {
      field: 'icon',
      slots: { default: 'icon' },
      title: $t('page.member.level.icon'),
      width: 90,
    },
    { field: 'name', minWidth: 140, title: $t('page.member.level.name') },
    { field: 'level', minWidth: 100, title: $t('page.member.level.number') },
    {
      field: 'experience',
      minWidth: 120,
      title: $t('page.member.level.experience'),
    },
    {
      field: 'discountPercent',
      formatter: ({ cellValue }) => `${cellValue}%`,
      minWidth: 110,
      title: $t('page.member.level.discount'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['member:level:update'], change: onStatusChange },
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
      minWidth: 140,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
