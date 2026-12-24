import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemOAuth2ClientApi } from '#/api/system/oauth2/client';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { UserTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { createFilePorts } from '#/services/file/ports';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

function useTagSelectProps(placeholder: string) {
  return {
    allowCreate: true,
    clearable: true,
    collapseTags: true,
    collapseTagsTooltip: true,
    filterable: true,
    multiple: true,
    options: [],
    placeholder,
  };
}

function formatStringList(value: unknown) {
  return Array.isArray(value) && value.length > 0 ? value.join(', ') : '-';
}

/** 新增/修改的表单 */
export function useFormSchema(): VbenFormSchema[] {
  const strongClientSecretSchema = z
    .string()
    .min(32, $t('page.system.oauth2.secretMin'))
    .max(255, $t('page.system.oauth2.secretMax'))
    .regex(/^[!-~]+$/, $t('page.system.oauth2.secretAscii'))
    .refine(
      (value) =>
        [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((pattern) =>
          pattern.test(value),
        ).length >= 3,
      $t('page.system.oauth2.secretStrength'),
    );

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
          $t('page.system.common.clientId'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'clientId',
      label: $t('page.system.common.clientId'),
      rules: 'required',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        maxlength: 255,
        placeholder: $t('page.system.oauth2.secretHint'),
      },
      dependencies: {
        rules: (values) =>
          values.id
            ? z.union([strongClientSecretSchema, z.literal('')]).optional()
            : strongClientSecretSchema,
        triggerFields: ['id'],
      },
      fieldName: 'secret',
      label: $t('page.system.oauth2.secret'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.oauth2.name'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.oauth2.name'),
      rules: 'required',
    },
    {
      component: 'ImageUpload',
      componentProps: {
        ports: createFilePorts('logo'),
        helpText: $t('page.system.oauth2.iconHint'),
        maxNumber: 1,
        maxSize: 2,
      },
      fieldName: 'logo',
      label: $t('page.system.oauth2.clientIcon'),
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
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
      }),
      fieldName: 'userType',
      label: $t('page.system.oauth2.subject'),
      rules: z
        .number({
          message: $t('ui.formRules.selectRequired', [
            $t('page.system.oauth2.subject'),
          ]),
        })
        .refine(
          (value) =>
            value === UserTypeEnum.MEMBER ||
            value === UserTypeEnum.ADMIN ||
            value === UserTypeEnum.CLIENT,
          $t('page.system.oauth2.invalidSubject'),
        ),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.oauth2.accessLifetime'),
        ]),
      },
      fieldName: 'accessTokenValiditySeconds',
      label: $t('page.system.oauth2.accessLifetime'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.oauth2.refreshLifetime'),
        ]),
      },
      fieldName: 'refreshTokenValiditySeconds',
      label: $t('page.system.oauth2.refreshLifetime'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: {
        ...useTagSelectProps($t('page.system.oauth2.redirectPlaceholder')),
      },
      fieldName: 'redirectUris',
      formItemClass: 'col-span-2',
      label: $t('page.system.oauth2.redirect'),
      rules: z
        .array(z.string())
        .min(
          1,
          $t('ui.formRules.required', [$t('page.system.oauth2.redirect')]),
        ),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        collapseTags: true,
        collapseTagsTooltip: true,
        multiple: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_OAUTH2_GRANT_TYPE,
          'string',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.oauth2.grantTypes'),
        ]),
      }),
      fieldName: 'authorizedGrantTypes',
      formItemClass: 'col-span-2',
      label: $t('page.system.oauth2.grantTypes'),
      rules: z
        .array(z.string())
        .min(
          1,
          $t('ui.formRules.selectRequired', [
            $t('page.system.oauth2.grantTypes'),
          ]),
        ),
    },
    {
      component: 'Select',
      componentProps: {
        ...useTagSelectProps(
          $t('ui.formRules.required', [$t('page.system.oauth2.scopes')]),
        ),
      },
      fieldName: 'scopes',
      label: $t('page.system.oauth2.scopes'),
      rules: z.array(z.string()),
    },
    {
      component: 'Select',
      componentProps: {
        ...useTagSelectProps(
          $t('ui.formRules.required', [$t('page.system.oauth2.autoScopes')]),
        ),
      },
      fieldName: 'autoApproveScopes',
      label: $t('page.system.oauth2.autoScopes'),
      rules: z.array(z.string()),
    },
    {
      component: 'Select',
      componentProps: {
        ...useTagSelectProps(
          $t('ui.formRules.required', [$t('page.system.oauth2.permissions')]),
        ),
      },
      fieldName: 'authorities',
      label: $t('page.system.oauth2.permissions'),
      rules: z.array(z.string()),
    },
    {
      component: 'Select',
      componentProps: {
        ...useTagSelectProps(
          $t('ui.formRules.required', [$t('page.system.oauth2.resources')]),
        ),
      },
      fieldName: 'resourceIds',
      label: $t('page.system.oauth2.resources'),
      rules: z.array(z.string()),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.oauth2.description'),
        ]),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'description',
      formItemClass: 'col-span-2',
      label: $t('page.system.oauth2.description'),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        placeholder: $t('page.system.oauth2.extraPlaceholder'),
        rows: 4,
      },
      fieldName: 'additionalInformation',
      formItemClass: 'col-span-2',
      label: $t('page.system.oauth2.extra'),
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
          $t('page.system.oauth2.name'),
        ]),
      },
      fieldName: 'name',
      label: $t('page.system.oauth2.name'),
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
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.oauth2.subject'),
        ]),
      }),
      fieldName: 'userType',
      label: $t('page.system.oauth2.subject'),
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
    row: SystemOAuth2ClientApi.OAuth2ClientRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemOAuth2ClientApi.OAuth2ClientRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.system.common.id'),
    },
    {
      field: 'clientId',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.system.common.clientId'),
    },
    {
      field: 'name',
      minWidth: 160,
      title: $t('page.system.oauth2.name'),
    },
    {
      cellRender: {
        name: 'CellImage',
        props: {
          fit: 'cover',
          style: 'width: 36px; height: 36px; border-radius: 6px;',
        },
      },
      field: 'logo',
      title: $t('page.system.oauth2.icon'),
      width: 80,
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['system:oauth2:client:update'],
          change: onStatusChange,
        },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      cellRender: {
        name: 'CellDict',
        props: {
          type: DICT_TYPE.USER_TYPE,
        },
      },
      field: 'userType',
      title: $t('page.system.oauth2.subject'),
      width: 100,
    },
    {
      cellRender: {
        name: 'CellDict',
        props: {
          multiple: true,
          noWrap: true,
          type: DICT_TYPE.SYSTEM_OAUTH2_GRANT_TYPE,
        },
      },
      field: 'authorizedGrantTypes',
      minWidth: 240,
      title: $t('page.system.oauth2.grantTypes'),
    },
    {
      field: 'redirectUris',
      formatter: ({ cellValue }) => formatStringList(cellValue),
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.oauth2.redirect'),
    },
    {
      field: 'accessTokenValiditySeconds',
      minWidth: 130,
      title: $t('page.system.oauth2.accessLifetime'),
    },
    {
      field: 'refreshTokenValiditySeconds',
      minWidth: 130,
      title: $t('page.system.oauth2.refreshLifetime'),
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
