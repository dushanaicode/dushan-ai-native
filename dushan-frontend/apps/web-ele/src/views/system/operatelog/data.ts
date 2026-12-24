import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';

import { $t } from '@vben/locales';

import { createUserSelectPorts } from '#/services/user-select/ports';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

/** 操作日志搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'UserSelectFormField',
      componentProps: {
        placeholder: $t('page.system.operateLog.operatorPlaceholder'),
        ports: createUserSelectPorts(),
        showDeptFilter: false,
      },
      fieldName: 'userId',
      label: $t('page.system.operateLog.operator'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.operateLog.module'),
        ]),
      },
      fieldName: 'type',
      label: $t('page.system.operateLog.module'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.operateLog.action'),
        ]),
      },
      fieldName: 'subType',
      label: $t('page.system.operateLog.action'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.operateLog.content'),
        ]),
      },
      fieldName: 'action',
      label: $t('page.system.operateLog.content'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        inputmode: 'numeric',
        placeholder: $t('ui.formRules.required', [
          $t('page.system.operateLog.businessId'),
        ]),
      },
      fieldName: 'bizId',
      label: $t('page.system.operateLog.businessId'),
      valueFormat: (value) => value || undefined,
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.system.operateLog.time'),
    },
  ];
}

/** 操作日志列表字段 */
export function useGridColumns(): VxeTableGridOptions['columns'] {
  return [
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.common.logId'),
    },
    {
      field: 'userInfo',
      formatter: ({ cellValue }) => {
        return cellValue?.nickname || cellValue?.username || '';
      },
      minWidth: 140,
      title: $t('page.system.operateLog.operator'),
    },
    {
      field: 'type',
      minWidth: 160,
      title: $t('page.system.operateLog.module'),
    },
    {
      field: 'subType',
      minWidth: 160,
      title: $t('page.system.operateLog.action'),
    },
    {
      field: 'action',
      minWidth: 260,
      showOverflow: 'tooltip',
      title: $t('page.system.operateLog.content'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.operateLog.time'),
    },
    {
      field: 'bizId',
      minWidth: 120,
      title: $t('page.system.operateLog.businessId'),
    },
    {
      field: 'userIp',
      minWidth: 160,
      title: $t('page.system.operateLog.ip'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
      width: 90,
    },
  ];
}
