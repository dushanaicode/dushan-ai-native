<script lang="ts" setup>
import type { SystemMenuApi } from '#/api/system/menu';
import type { SystemRoleApi } from '#/api/system/role';

import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElCheckbox, ElMessage, ElTree } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getMenuSimpleList } from '#/api/system/menu';
import { assignRoleMenu, getRoleMenuList } from '#/api/system/role';
import { useSessionOperation } from '#/services/session/operation';

import { isSuperAdminRole, useAssignMenuFormSchema } from '../data';

defineOptions({ name: 'SystemRoleAssignMenuForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

interface MenuTreeNode extends SystemMenuApi.MenuSimpleRespVO {
  children?: MenuTreeNode[];
  disabled: boolean;
}

const menuTree = ref<MenuTreeNode[]>([]);
const menuTreeRef = ref<InstanceType<typeof ElTree>>();
const menuLoading = ref(false);
const isHydrating = ref(false);
const isAllSelected = ref(false);
const isExpanded = ref(false);
const expandedKeys = ref<string[]>([]);
const loadReady = ref(false);
const loadError = ref('');
const isReadOnlyTarget = ref(false);
const targetRoleId = ref<null | string>(null);
const authorizationRevision = ref<null | number>(null);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 80,
  },
  layout: 'horizontal',
  schema: useAssignMenuFormSchema(),
  showDefaultActions: false,
});

function sameIdSet(actual: string[], expected: string[]): boolean {
  const actualSet = new Set(actual);
  const expectedSet = new Set(expected);
  if (actualSet.size !== expectedSet.size) return false;
  for (const id of expectedSet) {
    if (!actualSet.has(id)) return false;
  }
  return true;
}

function resolveAlertMessage(error: unknown, fallback: string): string {
  const resolved = getErrorMessage(error, fallback).trim();
  return resolved.length > 0 ? resolved : fallback;
}

function lockWithError(message: string, error?: unknown) {
  loadReady.value = false;
  loadError.value = message;
  modalApi.setState({ confirmDisabled: true });
  if (error === undefined) {
    ElMessage.error(message);
  } else {
    notifyError(error, message);
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (isReadOnlyTarget.value) {
      ElMessage.info($t('page.system.role.superAdminReadonly'));
      return;
    }
    if (
      !loadReady.value ||
      targetRoleId.value === null ||
      authorizationRevision.value === null
    ) {
      const message =
        loadError.value === ''
          ? $t('page.system.role.menuNotReady')
          : loadError.value;
      ElMessage.error(message);
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const menuIds = getCheckedMenuIds();
      await assignRoleMenu(
        targetRoleId.value,
        menuIds,
        authorizationRevision.value,
        operation.config.__session,
      );
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } catch (error) {
      if (!isCurrent()) return;
      if (error instanceof BusinessError && error.code === 409) {
        lockWithError(
          resolveAlertMessage(error, $t('page.system.role.menuChanged')),
          error,
        );
        return;
      }
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.role.saveMenuFailed');
      notifyError(error, fallback);
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      return;
    }

    resetState();
    modalApi.setState({ confirmDisabled: true });

    const data = modalApi.getData() as
      | null
      | Partial<SystemRoleApi.RoleRespVO>
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      lockWithError($t('page.system.role.missingMenuRole'));
      return;
    }

    targetRoleId.value = data.id;
    if (isSuperAdminRole(data)) {
      isReadOnlyTarget.value = true;
      await formApi.setValues({
        code: data.code,
        id: data.id,
        name: data.name,
      });
      if (!isCurrent()) return;
      modalApi.setState({ confirmDisabled: true });
      return;
    }
    modalApi.lock();
    try {
      const [simpleMenus, assignment] = await Promise.all([
        loadMenuTree(),
        getRoleMenuList(data.id),
      ]);
      if (!isCurrent()) return;
      const delegatableIds = new Set(
        simpleMenus.filter((item) => item.delegatable).map((item) => item.id),
      );
      const missingOrLocked = assignment.menuIds.filter(
        (id) => !delegatableIds.has(id),
      );
      if (missingOrLocked.length > 0) {
        throw new Error($t('page.system.role.unmappedGrants'));
      }

      authorizationRevision.value = assignment.authorizationRevision;
      await formApi.setValues({
        code: data.code,
        id: data.id,
        name: data.name,
      });
      if (!isCurrent()) return;

      isHydrating.value = true;
      await nextTick();
      if (!isCurrent()) return;
      try {
        const tree = menuTreeRef.value;
        if (!tree) {
          throw new Error($t('page.system.role.menuUnavailable'));
        }
        for (const id of assignment.menuIds) {
          if (!tree.getNode(id)) {
            throw new Error($t('page.system.role.missingMenus'));
          }
        }
        // 在严格模式下直接回填真实关系集合，保留仅父节点授权且不级联扩散到子项。
        tree.setCheckedKeys(assignment.menuIds);
        await nextTick();
        if (!isCurrent()) return;
        const hydratedIds = getCheckedMenuIds();
        if (!sameIdSet(hydratedIds, assignment.menuIds)) {
          throw new Error($t('page.system.role.uncheckedMenus'));
        }
      } finally {
        await nextTick();
        if (isCurrent()) isHydrating.value = false;
      }
      if (!isCurrent()) return;

      const allDelegatableIds = getDelegatableNodeIds(menuTree.value);
      isAllSelected.value =
        allDelegatableIds.length > 0 &&
        sameIdSet(assignment.menuIds, allDelegatableIds);
      loadReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.role.loadMenuFailed');
      lockWithError(resolveAlertMessage(error, fallback), error);
    } finally {
      modalApi.unlock();
    }
  },
});

async function loadMenuTree(): Promise<SystemMenuApi.MenuSimpleRespVO[]> {
  menuLoading.value = true;
  try {
    const data = await getMenuSimpleList();
    menuTree.value = buildMenuTree(data);
    return data;
  } finally {
    menuLoading.value = false;
  }
}

function resetState() {
  menuTree.value = [];
  isHydrating.value = false;
  isAllSelected.value = false;
  isExpanded.value = false;
  expandedKeys.value = [];
  loadReady.value = false;
  loadError.value = '';
  isReadOnlyTarget.value = false;
  targetRoleId.value = null;
  authorizationRevision.value = null;
  modalApi.setState({ confirmDisabled: false });
}

function getAllNodeIds(nodes: MenuTreeNode[], ids: string[] = []) {
  for (const node of nodes) {
    ids.push(node.id);
    if (node.children !== undefined && node.children.length > 0) {
      getAllNodeIds(node.children, ids);
    }
  }
  return ids;
}

function getDelegatableNodeIds(nodes: MenuTreeNode[], ids: string[] = []) {
  for (const node of nodes) {
    if (node.delegatable) {
      ids.push(node.id);
    }
    if (node.children !== undefined && node.children.length > 0) {
      getDelegatableNodeIds(node.children, ids);
    }
  }
  return ids;
}

function toggleSelectAll() {
  const tree = menuTreeRef.value;
  if (!loadReady.value || !tree) {
    ElMessage.error($t('page.system.role.selectMenus'));
    return;
  }
  const nextSelected = !isAllSelected.value;
  tree.setCheckedKeys(
    nextSelected ? getDelegatableNodeIds(menuTree.value) : [],
  );
  isAllSelected.value = nextSelected;
}

function setAllNodesExpanded(expanded: boolean) {
  const ids = getAllNodeIds(menuTree.value);
  expandedKeys.value = expanded ? ids : [];
  const tree = menuTreeRef.value;
  if (!tree) return;
  for (const id of ids) {
    const node = tree.getNode(id);
    if (node) {
      node.expanded = expanded;
    }
  }
}

function toggleExpandAll() {
  isExpanded.value = !isExpanded.value;
  setAllNodesExpanded(isExpanded.value);
}

function filterDelegatableMenus(
  list: SystemMenuApi.MenuSimpleRespVO[],
): SystemMenuApi.MenuSimpleRespVO[] {
  const byId = new Map<string, SystemMenuApi.MenuSimpleRespVO>();
  for (const item of list) {
    if (typeof item.delegatable !== 'boolean') {
      throw new TypeError($t('page.system.menu.missingGrantFlag'));
    }
    if (byId.has(item.id)) {
      throw new Error($t('page.system.menu.duplicateId', [item.id]));
    }
    byId.set(item.id, item);
  }

  for (const item of list) {
    if (item.parentId !== '0' && !byId.has(item.parentId)) {
      throw new Error(
        $t('page.system.menu.parentMissing', [item.id, item.parentId]),
      );
    }
  }

  const includedIds = new Set<string>();
  for (const item of list) {
    if (!item.delegatable) continue;
    const chain = new Set<string>();
    let current: SystemMenuApi.MenuSimpleRespVO = item;
    while (true) {
      if (chain.has(current.id)) {
        throw new Error($t('page.system.menu.cycle', [current.id]));
      }
      chain.add(current.id);
      if (includedIds.has(current.id)) break;
      includedIds.add(current.id);
      if (current.parentId === '0') break;
      const parent = byId.get(current.parentId);
      if (parent === undefined) {
        throw new Error(
          $t('page.system.menu.parentMissing', [current.id, current.parentId]),
        );
      }
      current = parent;
    }
  }

  return list.filter((item) => includedIds.has(item.id));
}

function buildMenuTree(list: SystemMenuApi.MenuSimpleRespVO[]) {
  const filteredList = filterDelegatableMenus(list);
  const nodeMap = new Map<string, MenuTreeNode>();
  const roots: MenuTreeNode[] = [];

  for (const item of filteredList) {
    nodeMap.set(item.id, { ...item, disabled: !item.delegatable });
  }

  for (const item of filteredList) {
    const node = nodeMap.get(item.id);
    if (node === undefined) {
      throw new Error($t('page.system.menu.nodeNotFound', [item.id]));
    }

    if (item.parentId === '0') {
      roots.push(node);
      continue;
    }

    const parentNode = nodeMap.get(item.parentId);
    if (parentNode === undefined) {
      throw new Error(
        $t('page.system.menu.parentMissing', [item.id, item.parentId]),
      );
    }
    if (parentNode.children === undefined) {
      parentNode.children = [];
    }
    parentNode.children.push(node);
  }

  return roots;
}

function getCheckedMenuIds(): string[] {
  const tree = menuTreeRef.value;
  if (!tree) {
    throw new Error($t('page.system.role.uninitializedMenu'));
  }
  const checkedNodes = tree.getCheckedNodes(false, true) as MenuTreeNode[];
  return [
    ...new Set(
      checkedNodes.filter((node) => node.delegatable).map((node) => node.id),
    ),
  ];
}
</script>

<template>
  <Modal class="w-1/2" :title="$t('page.system.role.menuPermission')">
    <ElAlert
      v-if="isReadOnlyTarget"
      :closable="false"
      :title="$t('page.system.role.superAdminReadonly')"
      class="mx-4 mb-3"
      show-icon
      type="info"
    />
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <Form class="mx-4" />

    <div class="mx-4 mb-4 grid grid-cols-[80px_1fr] gap-2">
      <div class="text-sm text-muted-foreground">
        {{ $t('page.system.role.menuPermission') }}
      </div>
      <ElTree
        ref="menuTreeRef"
        v-loading="menuLoading"
        :check-strictly="isHydrating"
        :data="menuTree"
        :default-expanded-keys="expandedKeys"
        :expand-on-click-node="false"
        :props="{ children: 'children', disabled: 'disabled', label: 'name' }"
        class="rounded border p-3"
        node-key="id"
        render-after-expand
        show-checkbox
      />
    </div>

    <template #prepend-footer>
      <div class="flex flex-auto items-center">
        <ElCheckbox
          :disabled="!loadReady || isReadOnlyTarget"
          :model-value="isAllSelected"
          @change="toggleSelectAll"
        >
          {{ $t('utils.export.all') }}
        </ElCheckbox>
        <ElCheckbox :model-value="isExpanded" @change="toggleExpandAll">
          {{ $t('page.system.role.expandAll') }}
        </ElCheckbox>
      </div>
    </template>
  </Modal>
</template>
