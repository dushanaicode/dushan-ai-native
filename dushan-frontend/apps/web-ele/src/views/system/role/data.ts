import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemRoleApi } from '#/api/system/role';
import type { SwitchStatusValue } from '#/constants/status';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export const SUPER_ADMIN_ROLE_CODE = 'super_admin';

export function isSuperAdminRole(
  role: null | Partial<Pick<SystemRoleApi.RoleRespVO, 'code'>> | undefined,
): boolean {
  return (
    role !== null && role !== undefined && role.code === SUPER_ADMIN_ROLE_CODE
  );
}

export function useFormSchema(): VbenFormSchema[] {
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
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [$t('page.system.role.name')]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.role.name'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 100,
        placeholder: $t('ui.formRules.required', [$t('page.system.role.code')]),
        showWordLimit: true,
      },
      fieldName: 'code',
      label: $t('page.system.role.code'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.displayOrder'),
        ]),
      },
      fieldName: 'sort',
      label: $t('page.system.common.displayOrder'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        maxlength: 500,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.role.remark'),
        ]),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'remark',
      label: $t('page.system.role.remark'),
      rules: z
        .string()
        .max(500, $t('page.system.common.remarkLimit'))
        .nullable()
        .optional(),
    },
  ];
}

export function useAssignDataPermissionFormSchema(): VbenFormSchema[] {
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
        disabled: true,
      },
      fieldName: 'name',
      label: $t('page.system.role.name'),
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'code',
      label: $t('page.system.role.code'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_DATA_SCOPE,
          'number',
        ),
      }),
      fieldName: 'dataScope',
      label: $t('page.system.role.scope'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'dataScopeDeptIds',
    },
  ];
}

export function useAssignMenuFormSchema(): VbenFormSchema[] {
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
        disabled: true,
      },
      fieldName: 'name',
      label: $t('page.system.role.name'),
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'code',
      label: $t('page.system.role.code'),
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
        placeholder: $t('ui.formRules.required', [$t('page.system.role.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.role.name'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('page.system.role.code')]),
      },
      fieldName: 'code',
      label: $t('page.system.role.code'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.role.status'),
        ]),
      }),
      fieldName: 'status',
      label: $t('page.system.role.status'),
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

export function useGridColumns(
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: SystemRoleApi.RoleRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemRoleApi.RoleRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.system.role.id'),
    },
    {
      field: 'name',
      minWidth: 150,
      title: $t('page.system.role.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.COMMON_BUILTIN_TYPE },
      },
      field: 'builtin',
      minWidth: 100,
      title: $t('page.system.common.builtin'),
    },
    {
      field: 'code',
      minWidth: 140,
      title: $t('page.system.role.code'),
    },
    {
      field: 'sort',
      minWidth: 100,
      title: $t('page.system.common.displayOrder'),
    },
    {
      field: 'remark',
      minWidth: 180,
      title: $t('page.system.role.remark'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['system:permission:role:update'],
          change: onStatusChange,
        },
      },
      field: 'status',
      title: $t('page.system.role.status'),
      width: 100,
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
      minWidth: 220,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
