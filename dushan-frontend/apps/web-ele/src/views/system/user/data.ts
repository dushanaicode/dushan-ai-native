import type { Ref } from 'vue';

import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AuthApi } from '#/api/core/auth';
import type { SystemDeptApi } from '#/api/system/dept';
import type { SystemUserApi } from '#/api/system/user';
import type { SwitchStatusValue } from '#/constants/status';

import { onMounted, ref } from 'vue';

import { z } from '#/adapter/form';
import { getSimpleDeptList } from '#/api/system/dept';
import { getSimplePostList } from '#/api/system/post';
import { getSimpleRoleList } from '#/api/system/role';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import {
  checkPasswordLength,
  loadPasswordPolicy,
  passwordLengthMessage,
} from '#/services/password-policy';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export interface DeptTreeNode extends SystemDeptApi.DeptSimpleRespVO {
  children?: DeptTreeNode[];
}

export interface PasswordPolicyState {
  error: Ref<string>;
  loading: Ref<boolean>;
  policy: Ref<AuthApi.PasswordPolicyRespVO | undefined>;
  retry: () => Promise<void>;
}

export function buildDeptTree(
  list: SystemDeptApi.DeptSimpleRespVO[],
): DeptTreeNode[] {
  if (!Array.isArray(list)) {
    throw new TypeError($t('page.system.user.invalidList'));
  }
  const nodeMap = new Map<string, DeptTreeNode>();
  const normalized: Array<{ node: DeptTreeNode; parentId: string }> = [];

  for (const item of list) {
    if (!item || typeof item.id !== 'string' || item.id.trim().length === 0) {
      throw new TypeError($t('page.system.user.invalidDeptId'));
    }
    if (typeof item.name !== 'string' || item.name.trim().length === 0) {
      throw new TypeError($t('page.system.user.missingName', [item.id]));
    }
    if (
      typeof item.parentId !== 'string' ||
      item.parentId.trim().length === 0
    ) {
      throw new TypeError($t('page.system.user.invalidParent', [item.id]));
    }
    if (nodeMap.has(item.id)) {
      throw new Error($t('page.system.user.duplicateId', [item.id]));
    }
    const node: DeptTreeNode = { ...item };
    nodeMap.set(item.id, node);
    normalized.push({ node, parentId: item.parentId });
  }

  const roots: DeptTreeNode[] = [];
  for (const { node, parentId } of normalized) {
    if (parentId === '0') {
      roots.push(node);
      continue;
    }
    if (parentId === node.id) {
      throw new Error($t('page.system.user.selfParent', [node.id]));
    }
    const parentNode = nodeMap.get(parentId);
    if (!parentNode) {
      throw new Error(
        $t('page.system.user.missingParent', [node.id, parentId]),
      );
    }
    if (!parentNode.children) {
      parentNode.children = [];
    }
    parentNode.children.push(node);
  }

  const visited = new Set<string>();
  const stack = [...roots];
  while (stack.length > 0) {
    const current = stack.pop()!;
    if (visited.has(current.id)) {
      throw new Error($t('page.system.user.deptCycle', [current.id]));
    }
    visited.add(current.id);
    if (current.children) {
      for (const child of current.children) {
        stack.push(child);
      }
    }
  }
  if (visited.size !== nodeMap.size) {
    throw new Error($t('page.system.user.disconnectedCycle'));
  }

  return roots;
}

export function usePasswordPolicyState(): PasswordPolicyState {
  const policy = ref<AuthApi.PasswordPolicyRespVO>();
  const loading = ref(false);
  const error = ref('');

  async function fetchPolicy() {
    loading.value = true;
    error.value = '';
    try {
      policy.value = await loadPasswordPolicy();
    } catch (error_) {
      policy.value = undefined;
      error.value =
        error_ instanceof Error && error_.message.trim().length > 0
          ? $t('page.system.user.passwordPolicyError', [error_.message])
          : $t('page.system.user.passwordPolicyUnavailable');
    } finally {
      loading.value = false;
    }
  }

  onMounted(fetchPolicy);

  return { error, loading, policy, retry: fetchPolicy };
}

function createPasswordRules(
  requiredMessage: string,
  passwordPolicy: Ref<AuthApi.PasswordPolicyRespVO | undefined>,
) {
  return z
    .string({ message: requiredMessage })
    .min(1, requiredMessage)
    .superRefine((value, ctx) => {
      const policy = passwordPolicy.value;
      if (!value || !policy) return;
      const issue = checkPasswordLength(value, policy);
      if (issue)
        ctx.addIssue({
          code: 'custom',
          message: passwordLengthMessage(issue, policy),
        });
    });
}

export function useFormSchema(
  policyState?: PasswordPolicyState,
  mode?: Ref<'create' | 'edit'>,
): VbenFormSchema[] {
  const dictionary = useDictionary();
  const resolvedPolicyState = policyState ?? usePasswordPolicyState();
  const isEdit = mode !== undefined && mode.value === 'edit';
  const passwordRules = createPasswordRules(
    $t('authentication.changePassword.userPasswordTip'),
    resolvedPolicyState.policy,
  );
  return [
    {
      component: 'Input',
      hide: true,
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.user.account'),
        ]),
        showWordLimit: true,
      },
      disabled: isEdit,
      fieldName: 'username',
      label: $t('page.system.user.account'),
      rules: z
        .string({
          required_error: $t('ui.formRules.required', [
            $t('page.system.user.account'),
          ]),
        })
        .min(1, $t('ui.formRules.required', [$t('page.system.user.account')]))
        .regex(/^[a-zA-Z0-9]+$/, $t('page.system.user.accountFormat'))
        .min(4, $t('page.system.user.accountLength'))
        .max(30, $t('page.system.user.accountLength')),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.changePassword.userPasswordTip'),
        showWordLimit: true,
      },
      fieldName: 'password',
      hide: isEdit,
      label: $t('authentication.changePassword.userPassword'),
      rules: passwordRules,
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.user.nickname'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'nickname',
      label: $t('page.system.user.nickname'),
      rules: 'required',
    },
    {
      component: 'ApiTreeSelect',
      componentProps: {
        api: async () => {
          const data = await getSimpleDeptList();
          return buildDeptTree(data);
        },
        checkStrictly: true,
        childrenField: 'children',
        clearable: true,
        labelField: 'name',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.user.department'),
        ]),
        defaultExpandAll: true,
        valueField: 'id',
      },
      fieldName: 'deptId',
      label: $t('page.system.user.department'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimplePostList,
        clearable: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.post.entity'),
        ]),
        valueField: 'id',
      },
      fieldName: 'postIds',
      label: $t('page.system.post.entity'),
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
        .optional(),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 11,
        placeholder: $t('page.member.user.mobilePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'mobile',
      label: $t('page.member.user.mobile'),
      rules: 'mobile',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.SYSTEM_USER_SEX, 'number'),
      }),
      fieldName: 'sex',
      label: $t('page.system.user.gender'),
    },
    {
      component: 'Textarea',
      componentProps: {
        maxlength: 200,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.remark'),
        ]),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'remark',
      formItemClass: 'md:col-span-2',
      label: $t('page.system.common.remark'),
    },
  ];
}

export function useResetPasswordFormSchema(
  policyState?: PasswordPolicyState,
): VbenFormSchema[] {
  const resolvedPolicyState = policyState ?? usePasswordPolicyState();
  const passwordRules = createPasswordRules(
    $t('authentication.changePassword.newPasswordTip'),
    resolvedPolicyState.policy,
  );
  return [
    {
      component: 'Input',
      hide: true,
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'username',
      label: $t('page.system.user.account'),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.changePassword.newPasswordTip'),
        showWordLimit: true,
      },
      fieldName: 'password',
      label: $t('authentication.changePassword.newPassword'),
      rules: passwordRules,
    },
  ];
}

export function useAssignRoleFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      hide: true,
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'username',
      label: $t('page.system.user.account'),
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'nickname',
      label: $t('page.system.user.nickname'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleRoleList,
        clearable: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.role.entity'),
        ]),
        valueField: 'id',
      },
      fieldName: 'roleIds',
      label: $t('page.system.role.entity'),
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
          $t('page.system.user.account'),
        ]),
      },
      fieldName: 'username',
      label: $t('page.system.user.account'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.mobilePlaceholder'),
      },
      fieldName: 'mobile',
      label: $t('page.member.user.mobile'),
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

export function useGridColumns(
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: SystemUserApi.UserRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemUserApi.UserRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 80,
      title: $t('page.system.common.userId'),
    },
    {
      field: 'username',
      minWidth: 140,
      title: $t('page.system.user.account'),
    },
    {
      field: 'nickname',
      minWidth: 140,
      title: $t('page.system.user.nickname'),
    },
    {
      field: 'deptName',
      minWidth: 140,
      title: $t('page.system.dept.entity'),
    },
    {
      field: 'mobile',
      minWidth: 140,
      title: $t('page.member.user.mobile'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:user:update'], change: onStatusChange },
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
      minWidth: 240,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
