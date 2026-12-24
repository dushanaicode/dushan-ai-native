import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSocialClientApi } from '#/api/system/social/client';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSocialProviderTypes } from '#/api/system/social/client';
import { DICT_TYPE } from '#/constants/dict-types';
import { SystemUserSocialTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function isWechatEnterprise(values: Record<string, any>) {
  return (
    values.socialType === SystemUserSocialTypeEnum.WECHAT_ENTERPRISE.type ||
    values.socialType === SystemUserSocialTypeEnum.WECHAT_ENTERPRISE_v2.type
  );
}

/** 新增/修改的表单 */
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
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.socialClient.name'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.socialClient.name'),
      rules: 'required',
    },
    {
      component: 'ApiSelect',
      componentProps: {
        clearable: true,
        api: getSocialProviderTypes,
        labelField: 'name',
        valueField: 'type',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.socialClient.provider'),
        ]),
      },
      defaultValue: undefined,
      fieldName: 'socialType',
      label: $t('page.system.socialClient.provider'),
      rules: z.number({
        invalid_type_error: $t('ui.formRules.selectRequired', [
          $t('page.system.socialClient.provider'),
        ]),
        required_error: $t('ui.formRules.selectRequired', [
          $t('page.system.socialClient.provider'),
        ]),
      }),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
      }),
      fieldName: 'userType',
      label: $t('page.system.common.userType'),
      rules: z.number(),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.system.socialClient.clientIdPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'clientId',
      label: $t('page.system.common.clientId'),
      rules: 'required',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        maxlength: 32_768,
        placeholder: $t('page.system.socialClient.secretPlaceholder'),
      },
      fieldName: 'clientSecret',
      label: $t('page.system.socialClient.secret'),
      dependencies: {
        resolve: ({ values }) => ({
          rules: values.id
            ? z.string().optional()
            : z
                .string()
                .min(1, $t('page.system.socialClient.secretPlaceholder')),
        }),
        triggerFields: ['id'],
      },
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.system.socialClient.webAppPlaceholder'),
        showWordLimit: true,
      },
      dependencies: {
        resolve: ({ values }) => ({
          rules: isWechatEnterprise(values)
            ? z
                .string()
                .min(1, $t('page.system.socialClient.webAppPlaceholder'))
            : z.string().optional(),
          show: isWechatEnterprise(values),
        }),
        triggerFields: ['socialType'],
      },
      fieldName: 'agentId',
      label: 'Agent ID',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.DISABLED),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        placeholder: $t('page.system.socialClient.configPlaceholder'),
        rows: 5,
      },
      fieldName: 'authConfigJson',
      formItemClass: 'col-span-2',
      label: $t('page.system.socialClient.config'),
    },
  ];
}

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.socialClient.name'),
        ]),
      },
      fieldName: 'name',
      label: $t('page.system.socialClient.name'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        clearable: true,
        api: getSocialProviderTypes,
        labelField: 'name',
        valueField: 'type',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.socialClient.provider'),
        ]),
      },
      fieldName: 'socialType',
      label: $t('page.system.socialClient.provider'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.userType'),
        ]),
      }),
      fieldName: 'userType',
      label: $t('page.system.common.userType'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.clientId'),
        ]),
      },
      fieldName: 'clientId',
      label: $t('page.system.common.clientId'),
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
      label: $t('page.system.common.createTime'),
    },
  ];
}

/** 列表的字段 */
export function useGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: SystemSocialClientApi.SocialClientRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemSocialClientApi.SocialClientRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.system.common.id'),
    },
    {
      field: 'name',
      minWidth: 150,
      title: $t('page.system.socialClient.name'),
    },
    {
      field: 'socialType',
      minWidth: 130,
      slots: { default: 'socialType' },
      title: $t('page.system.socialClient.provider'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.USER_TYPE },
      },
      field: 'userType',
      minWidth: 110,
      title: $t('page.system.common.userType'),
    },
    {
      field: 'clientId',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.system.common.clientId'),
    },
    {
      field: 'agentId',
      minWidth: 120,
      showOverflow: 'tooltip',
      title: 'Agent ID',
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['system:social:client:update'],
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
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 130,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
