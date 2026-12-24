import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSignInConfigApi } from '#/api/member/sign-in-config';
import type { SwitchStatusValue } from '#/constants/status';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';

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
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('page.member.signIn.dayPlaceholder'),
        precision: 0,
      },
      fieldName: 'day',
      label: $t('page.member.signIn.days'),
      rules: z
        .number({ message: $t('page.member.signIn.dayRequired') })
        .int()
        .min(1, $t('page.member.signIn.dayMin')),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('page.member.signIn.pointsPlaceholder'),
        precision: 0,
      },
      fieldName: 'point',
      label: $t('page.member.signIn.points'),
      rules: z
        .number({ message: $t('page.member.signIn.pointsPlaceholder') })
        .int()
        .min(0, $t('page.member.signIn.pointsMin'))
        .default(0),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('page.member.signIn.experiencePlaceholder'),
        precision: 0,
      },
      fieldName: 'experience',
      label: $t('page.member.signIn.experience'),
      rules: z
        .number({ message: $t('page.member.signIn.experiencePlaceholder') })
        .int()
        .min(0, $t('page.member.signIn.experienceMin'))
        .default(0),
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
  ];
}

export function useGridColumns(
  onStatusChange: (
    status: SwitchStatusValue,
    row: MemberSignInConfigApi.SignInConfigRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberSignInConfigApi.SignInConfigRespVO>['columns'] {
  return [
    { field: 'id', minWidth: 160, title: $t('page.member.signIn.ruleId') },
    {
      field: 'day',
      formatter: ({ cellValue }) => $t('page.member.signIn.day', [cellValue]),
      minWidth: 120,
      title: $t('page.member.signIn.days'),
    },
    { field: 'point', minWidth: 110, title: $t('page.member.signIn.points') },
    {
      field: 'experience',
      minWidth: 110,
      title: $t('page.member.signIn.experience'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['member:sign-in-config:update'],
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
      minWidth: 140,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
