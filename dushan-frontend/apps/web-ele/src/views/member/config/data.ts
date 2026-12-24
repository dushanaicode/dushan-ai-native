import type { VbenFormSchema } from '#/adapter/form';
import type { MemberConfigApi } from '#/api/member/config';

import { h } from 'vue';

import { i18n } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { buildDocUrl, useDocLinkConfig } from '#/services/doc-links';

export const MEMBER_POINT_EXPIRE_TYPE = {
  END_OF_YEAR: 3,
  FIXED_DAYS: 1,
  FIXED_MONTHS: 2,
  NEVER: 0,
} as const;

export interface MemberConfigFormValues {
  deletionRetentionDays: number;
  pointExpireType: number;
  pointExpireValue: number;
  pointTradeDeductEnable: boolean;
  pointTradeDeductMaxPriceYuan: number;
  pointTradeDeductUnitPriceYuan: number;
  pointTradeGivePoint: number;
}

export function requiresExpireValue(expireType: unknown): boolean {
  return (
    expireType === MEMBER_POINT_EXPIRE_TYPE.FIXED_DAYS ||
    expireType === MEMBER_POINT_EXPIRE_TYPE.FIXED_MONTHS
  );
}

function assertValidConfigResp(config: MemberConfigApi.ConfigRespVO): void {
  if (!config || typeof config !== 'object') {
    throw new Error($t('page.member.config.invalidResponse'));
  }
  if (
    config.id !== null &&
    (typeof config.id !== 'string' || config.id.trim().length === 0)
  ) {
    throw new Error($t('page.member.config.invalidId'));
  }
  if (
    !Number.isInteger(config.deletionRetentionDays) ||
    config.deletionRetentionDays < 180 ||
    typeof config.pointTradeDeductEnable !== 'boolean' ||
    !Number.isInteger(config.pointExpireType) ||
    !Number.isInteger(config.pointExpireValue) ||
    !Number.isInteger(config.pointTradeDeductMaxPrice) ||
    !Number.isInteger(config.pointTradeDeductUnitPrice) ||
    !Number.isInteger(config.pointTradeGivePoint)
  ) {
    throw new TypeError($t('page.member.config.invalidFields'));
  }
}

/** 将后端分单位配置转换为前端元展示表单值。 */
export function configRespToFormValues(
  config: MemberConfigApi.ConfigRespVO,
): MemberConfigFormValues {
  assertValidConfigResp(config);
  return {
    deletionRetentionDays: config.deletionRetentionDays,
    pointExpireType: config.pointExpireType,
    pointExpireValue: config.pointExpireValue,
    pointTradeDeductEnable: config.pointTradeDeductEnable,
    pointTradeDeductMaxPriceYuan: Number(
      (config.pointTradeDeductMaxPrice / 100).toFixed(2),
    ),
    pointTradeDeductUnitPriceYuan: Number(
      (config.pointTradeDeductUnitPrice / 100).toFixed(2),
    ),
    pointTradeGivePoint: config.pointTradeGivePoint,
  };
}

/** 将表单值转换为后端分单位保存载荷。 */
export function formValuesToConfigSaveReq(
  values: MemberConfigFormValues,
): MemberConfigApi.ConfigValues {
  if (
    !Number.isInteger(values.deletionRetentionDays) ||
    values.deletionRetentionDays < 180 ||
    typeof values.pointTradeDeductEnable !== 'boolean' ||
    !Number.isFinite(values.pointTradeDeductMaxPriceYuan) ||
    !Number.isFinite(values.pointTradeDeductUnitPriceYuan) ||
    !Number.isFinite(values.pointTradeGivePoint) ||
    !Number.isInteger(values.pointExpireType)
  ) {
    throw new TypeError($t('page.member.config.incomplete'));
  }
  const needsValue = requiresExpireValue(values.pointExpireType);
  if (
    needsValue &&
    (!Number.isFinite(values.pointExpireValue) ||
      Math.trunc(values.pointExpireValue) < 1)
  ) {
    throw new Error($t('page.member.config.positiveExpiry'));
  }
  return {
    deletionRetentionDays: values.deletionRetentionDays,
    pointExpireType: values.pointExpireType,
    pointExpireValue: needsValue ? Math.trunc(values.pointExpireValue) : 0,
    pointTradeDeductEnable: values.pointTradeDeductEnable,
    pointTradeDeductMaxPrice: Math.round(
      values.pointTradeDeductMaxPriceYuan * 100,
    ),
    pointTradeDeductUnitPrice: Math.round(
      values.pointTradeDeductUnitPriceYuan * 100,
    ),
    pointTradeGivePoint: Math.trunc(values.pointTradeGivePoint),
  };
}

/** 过期策略与数值必须一起校验，其余字段分别比较原值。 */
export function changedConfig(
  current: MemberConfigApi.ConfigRespVO,
  values: MemberConfigApi.ConfigValues,
): MemberConfigApi.ConfigSaveReqVO {
  const expiryChanged =
    current.pointExpireType !== values.pointExpireType ||
    current.pointExpireValue !== values.pointExpireValue;
  const keys = (
    Object.keys(values) as (keyof MemberConfigApi.ConfigValues)[]
  ).filter(
    (key) =>
      current[key] !== values[key] ||
      (expiryChanged &&
        (key === 'pointExpireType' || key === 'pointExpireValue')),
  );
  return {
    ...Object.fromEntries(keys.map((key) => [key, values[key]])),
    original: Object.fromEntries(keys.map((key) => [key, current[key]])),
  };
}

export function useFormSchema(
  readonly: (() => boolean) | boolean,
): VbenFormSchema[] {
  const dictionary = useDictionary();
  const isDisabled = () =>
    typeof readonly === 'function' ? readonly() : readonly;

  return [
    {
      component: 'Divider',
      componentProps: {
        contentPosition: 'left',
      },
      fieldName: 'deductDivider',
      formItemClass: 'md:col-span-2',
      hideLabel: true,
      renderComponentContent: () => ({
        default: () => $t('page.member.config.redemption'),
      }),
    },
    {
      component: 'Switch',
      componentProps: () => ({
        disabled: isDisabled(),
      }),
      fieldName: 'pointTradeDeductEnable',
      formItemClass: 'md:col-span-2',
      help: $t('page.member.config.redemptionHelp'),
      label: $t('page.member.config.enableRedemption'),
      rules: z.boolean({ message: $t('page.member.config.enableRequired') }),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        min: 0,
        placeholder: $t('page.member.config.ratePlaceholder'),
        precision: 2,
        step: 0.01,
      }),
      fieldName: 'pointTradeDeductUnitPriceYuan',
      help: $t('page.member.config.rateHelp'),
      label: $t('page.member.config.rate'),
      rules: z
        .number({ message: $t('page.member.config.rateRequired') })
        .min(0, $t('page.member.config.rateMin')),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        min: 0,
        placeholder: $t('page.member.config.limitPlaceholder'),
        precision: 2,
        step: 0.01,
      }),
      fieldName: 'pointTradeDeductMaxPriceYuan',
      help: $t('page.member.config.limitHelp'),
      label: $t('page.member.config.limit'),
      rules: z
        .number({ message: $t('page.member.config.limitRequired') })
        .min(0, $t('page.member.config.limitMin')),
    },
    {
      component: 'Divider',
      componentProps: {
        contentPosition: 'left',
      },
      fieldName: 'giveAndExpireDivider',
      formItemClass: 'md:col-span-2',
      hideLabel: true,
      renderComponentContent: () => ({
        default: () => $t('page.member.config.earning'),
      }),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        min: 0,
        placeholder: $t('page.member.config.rewardPlaceholder'),
        precision: 0,
      }),
      fieldName: 'pointTradeGivePoint',
      help: $t('page.member.config.rewardHelp'),
      label: $t('page.member.config.reward'),
      rules: z
        .number({ message: $t('page.member.config.rewardRequired') })
        .int()
        .min(0, $t('page.member.config.rewardMin')),
    },
    {
      component: 'Select',
      componentProps: () => ({
        disabled: isDisabled(),
        options: dictionary.getDictOptions(
          DICT_TYPE.MEMBER_POINT_EXPIRE_TYPE,
          'number',
        ),
        placeholder: $t('page.member.config.expiryPlaceholder'),
      }),
      fieldName: 'pointExpireType',
      label: $t('page.member.config.expiry'),
      rules: z.number({ message: $t('page.member.config.expiryPlaceholder') }),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        min: 1,
        placeholder: $t('page.member.config.durationPlaceholder'),
        precision: 0,
      }),
      dependencies: {
        componentProps: (values) => ({
          min: 1,
          placeholder:
            values.pointExpireType === MEMBER_POINT_EXPIRE_TYPE.FIXED_DAYS
              ? $t('page.member.config.daysPlaceholder')
              : $t('page.member.config.monthsPlaceholder'),
          precision: 0,
        }),
        rules: (values) =>
          requiresExpireValue(values.pointExpireType)
            ? z
                .number({ message: $t('page.member.config.durationRequired') })
                .int()
                .min(1, $t('page.member.config.positiveExpiry'))
            : z.number().optional(),
        show: (values) => requiresExpireValue(values.pointExpireType),
        triggerFields: ['pointExpireType'],
      },
      fieldName: 'pointExpireValue',
      help: $t('page.member.config.durationHelp'),
      label: $t('page.member.config.duration'),
    },
    {
      component: 'Divider',
      componentProps: { contentPosition: 'left' },
      fieldName: 'retentionDivider',
      formItemClass: 'md:col-span-2',
      hideLabel: true,
      renderComponentContent: () => ({
        default: () => $t('member.retention.title'),
      }),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        placeholder: $t('member.retention.placeholder'),
      }),
      description: () => {
        const description = $t('member.retention.description');
        const { docSite } = useDocLinkConfig();
        if (!docSite) return description;

        const locale = i18n.global.locale.value === 'zh-CN' ? 'zh-hans' : 'en';
        const path = `${locale}/dushan-ai-native/guide/deployment/data-retention`;
        return h('span', [
          description,
          h(
            'a',
            {
              class: 'ml-1 text-primary hover:underline',
              href: buildDocUrl(docSite, path, {
                channel: 'doc_alert',
                content: path,
              }),
              rel: 'noopener noreferrer',
              target: '_blank',
            },
            $t('page.infra.job.retentionGuide'),
          ),
        ]);
      },
      fieldName: 'deletionRetentionDays',
      formItemClass: 'md:col-span-2',
      label: $t('member.retention.days'),
      rules: z
        .number({ message: $t('member.retention.invalid') })
        .int($t('member.retention.invalid'))
        .min(180, $t('member.retention.invalid'))
        .max(2_147_483_647, $t('member.retention.invalid')),
    },
  ];
}
