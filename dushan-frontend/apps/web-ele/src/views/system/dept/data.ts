import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemDeptApi } from '#/api/system/dept';
import type { SwitchStatusValue } from '#/constants/status';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSimpleDeptList } from '#/api/system/dept';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import { createUserSelectPorts } from '#/services/user-select/ports';

interface DeptTreeNode extends SystemDeptApi.DeptSimpleRespVO {
  children?: DeptTreeNode[];
}

function buildDeptTree(
  list: SystemDeptApi.DeptSimpleRespVO[],
  excludeId?: string,
): DeptTreeNode[] {
  const nodeMap = new Map<string, DeptTreeNode>();
  const roots: DeptTreeNode[] = [];

  // 保留被排除节点的挂载点，子节点随整棵子树一起隐藏。
  for (const item of list) {
    nodeMap.set(item.id, { ...item });
  }

  for (const item of list) {
    if (item.id === excludeId) continue;

    const node = nodeMap.get(item.id);
    if (!node) continue;

    if (typeof item.parentId !== 'string' || item.parentId.length === 0) {
      throw new Error($t('page.system.dept.missingParent', [item.id]));
    }
    const parentId = item.parentId;
    const parentNode = nodeMap.get(parentId);
    if (parentId !== '0' && parentNode) {
      parentNode.children ||= [];
      parentNode.children.push(node);
    } else {
      roots.push(node);
    }
  }

  return roots;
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
      component: 'ApiTreeSelect',
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({
          componentProps: {
            api: async () => {
              const data = await getSimpleDeptList();
              return [
                {
                  children: buildDeptTree(data, values.id),
                  id: '0',
                  name: $t('page.system.dept.root'),
                },
              ];
            },
            checkStrictly: true,
            childrenField: 'children',
            clearable: true,
            labelField: 'name',
            placeholder: $t('ui.formRules.selectRequired', [
              $t('page.system.dept.parent'),
            ]),
            defaultExpandAll: true,
            valueField: 'id',
          },
        }),
      },
      fieldName: 'parentId',
      label: $t('page.system.dept.parent'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [$t('page.system.dept.name')]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.dept.name'),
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
      component: 'UserSelectFormField',
      componentProps: {
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.dept.leader'),
        ]),
        ports: createUserSelectPorts(),
        showDeptFilter: true,
      },
      fieldName: 'leaderUserId',
      label: $t('page.system.dept.leader'),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 11,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.dept.phone'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'phone',
      label: $t('page.system.dept.phone'),
      rules: 'mobile',
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 50,
        placeholder: $t('page.member.user.emailPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'email',
      label: $t('page.member.user.email'),
      rules: z
        .union([
          z.string().email($t('page.member.user.emailInvalid')),
          z.literal(''),
        ])
        .nullable()
        .optional(),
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

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [$t('page.system.dept.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.dept.name'),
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
  getLeaderName?: (userId: string) => string | undefined,
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: any,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemDeptApi.DeptRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      align: 'left',
      field: 'name',
      fixed: 'left',
      minWidth: 220,
      title: $t('page.system.dept.name'),
      treeNode: true,
    },
    {
      field: 'leaderUserId',
      formatter: ({ cellValue }) => getLeaderName?.(cellValue) || '-',
      minWidth: 140,
      title: $t('page.system.dept.leader'),
    },
    {
      field: 'sort',
      minWidth: 100,
      title: $t('page.system.common.displayOrder'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:dept:update'], change: onStatusChange },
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
      minWidth: 220,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
