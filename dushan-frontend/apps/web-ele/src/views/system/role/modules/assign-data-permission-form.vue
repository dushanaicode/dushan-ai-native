<script lang="ts" setup>
import type { SystemDeptApi } from '#/api/system/dept';
import type { SystemRoleApi } from '#/api/system/role';

import { computed, nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { isEmpty } from '@vben/utils';

import { ElAlert, ElCheckbox, ElMessage, ElTree } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getSimpleDeptList } from '#/api/system/dept';
import { assignRoleDataScope, getRole } from '#/api/system/role';
import { DataScope } from '#/constants/data-scope';
import { useSessionOperation } from '#/services/session/operation';

import { isSuperAdminRole, useAssignDataPermissionFormSchema } from '../data';

defineOptions({ name: 'SystemRoleAssignDataPermissionForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

interface DeptTreeNode extends SystemDeptApi.DeptSimpleRespVO {
  children?: DeptTreeNode[];
}

const SNOWFLAKE_ID_PATTERN = /^[1-9][0-9]{0,18}$/;
const SNOWFLAKE_CURSOR_PATTERN = /^(0|[1-9][0-9]{0,18})$/;

const deptTree = ref<DeptTreeNode[]>([]);
const deptTreeRef = ref<InstanceType<typeof ElTree>>();
const deptLoading = ref(false);
const isAllSelected = ref(false);
const isExpanded = ref(false);
const linkParentChild = ref(true);
const isHydrating = ref(false);
const expandedKeys = ref<string[]>([]);
const dataScopeValue = ref<number>();
const loadReady = ref(false);
const loadError = ref('');
const isReadOnlyTarget = ref(false);
const targetRoleId = ref<null | string>(null);
const authorizationRevision = ref<null | number>(null);

const showDeptTree = computed(() => {
  return dataScopeValue.value === DataScope.DEPT_CUSTOM;
});

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 80,
  },
  handleValuesChange(values, fieldsChanged) {
    if (fieldsChanged.includes('dataScope')) {
      dataScopeValue.value = values.dataScope;
      if (values.dataScope === DataScope.DEPT_CUSTOM) {
        void nextTick(() => expandAll());
      }
    }
  },
  layout: 'horizontal',
  schema: useAssignDataPermissionFormSchema(),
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

function lockReadOnlyTarget() {
  isReadOnlyTarget.value = true;
  loadReady.value = false;
  formApi.updateSchema([{ disabled: true, fieldName: 'dataScope' }]);
  modalApi.setState({ confirmDisabled: true });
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
          ? $t('page.system.role.dataNotReady')
          : loadError.value;
      ElMessage.error(message);
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as {
      dataScope: number;
      id: string;
    };
    if (!isCurrent()) return;
    let dataScopeDeptIds: string[] | undefined;
    if (values.dataScope === DataScope.DEPT_CUSTOM) {
      try {
        dataScopeDeptIds = getCheckedDeptIds();
      } catch (error) {
        const message =
          error instanceof Error
            ? error.message
            : $t('page.system.role.treeNotReady');
        ElMessage.error(message);
        return;
      }
      if (isEmpty(dataScopeDeptIds)) {
        ElMessage.warning($t('page.system.role.selectScope'));
        return;
      }
    }

    modalApi.lock();
    try {
      await assignRoleDataScope(
        targetRoleId.value,
        values.dataScope,
        authorizationRevision.value,
        dataScopeDeptIds,
        operation.config,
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
          resolveAlertMessage(error, $t('page.system.role.dataChanged')),
          error,
        );
        return;
      }
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.role.saveDataFailed');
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
      lockWithError($t('page.system.role.missingDataRole'));
      return;
    }

    targetRoleId.value = data.id;
    if (isSuperAdminRole(data)) {
      await formApi.setValues({
        code: data.code,
        id: data.id,
        name: data.name,
      });
      if (!isCurrent()) return;
      lockReadOnlyTarget();
      return;
    }
    modalApi.lock();
    try {
      const [deptList, detail] = await Promise.all([
        loadDeptTree(),
        getRole(data.id),
      ]);
      if (!isCurrent()) return;
      if (isSuperAdminRole(detail)) {
        dataScopeValue.value = detail.dataScope;
        await formApi.setValues(detail);
        if (!isCurrent()) return;
        lockReadOnlyTarget();
        return;
      }
      authorizationRevision.value = detail.authorizationRevision;
      dataScopeValue.value = detail.dataScope;
      await formApi.setValues(detail);
      if (!isCurrent()) return;

      if (detail.dataScope === DataScope.DEPT_CUSTOM) {
        if (!Array.isArray(detail.dataScopeDeptIds)) {
          throw new TypeError($t('page.system.role.missingDepartments'));
        }
        const deptIdSet = new Set(deptList.map((item) => item.id));
        const missingDeptIds = detail.dataScopeDeptIds.filter(
          (id) => !deptIdSet.has(id),
        );
        if (missingDeptIds.length > 0) {
          throw new Error($t('page.system.role.unmappedDepartments'));
        }

        isHydrating.value = true;
        await nextTick();
        if (!isCurrent()) return;
        try {
          const tree = deptTreeRef.value;
          if (!tree) {
            throw new Error($t('page.system.role.treeUnavailable'));
          }
          expandAll();
          tree.setCheckedKeys(detail.dataScopeDeptIds);
          await nextTick();
          if (!isCurrent()) return;
          const hydratedIds = getCheckedDeptIds();
          if (!sameIdSet(hydratedIds, detail.dataScopeDeptIds)) {
            throw new Error($t('page.system.role.uncheckedDepartments'));
          }
        } finally {
          await nextTick();
          if (isCurrent()) isHydrating.value = false;
        }
        if (!isCurrent()) return;
      }

      loadReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.role.loadDataFailed');
      lockWithError(resolveAlertMessage(error, fallback), error);
    } finally {
      modalApi.unlock();
    }
  },
});

async function loadDeptTree(): Promise<SystemDeptApi.DeptSimpleRespVO[]> {
  deptLoading.value = true;
  try {
    const data = await getSimpleDeptList();
    deptTree.value = buildDeptTree(data);
    return data;
  } finally {
    deptLoading.value = false;
  }
}

function resetState() {
  deptTree.value = [];
  isAllSelected.value = false;
  isExpanded.value = false;
  linkParentChild.value = true;
  isHydrating.value = false;
  expandedKeys.value = [];
  dataScopeValue.value = undefined;
  loadReady.value = false;
  loadError.value = '';
  isReadOnlyTarget.value = false;
  targetRoleId.value = null;
  authorizationRevision.value = null;
  formApi.updateSchema([{ disabled: false, fieldName: 'dataScope' }]);
  modalApi.setState({ confirmDisabled: false });
}

function getAllNodeIds(nodes: DeptTreeNode[], ids: string[] = []) {
  for (const node of nodes) {
    ids.push(node.id);
    if (node.children !== undefined && node.children.length > 0) {
      getAllNodeIds(node.children, ids);
    }
  }
  return ids;
}

function toggleSelectAll() {
  const tree = deptTreeRef.value;
  if (!loadReady.value || !tree) {
    ElMessage.error($t('page.system.role.selectDepartments'));
    return;
  }
  const nextSelected = !isAllSelected.value;
  tree.setCheckedKeys(nextSelected ? getAllNodeIds(deptTree.value) : []);
  isAllSelected.value = nextSelected;
}

function setAllNodesExpanded(expanded: boolean) {
  const ids = getAllNodeIds(deptTree.value);
  expandedKeys.value = expanded ? ids : [];
  const tree = deptTreeRef.value;
  if (!tree) return;
  for (const id of ids) {
    const node = tree.getNode(id);
    if (node) {
      node.expanded = expanded;
    }
  }
}

function expandAll() {
  isExpanded.value = true;
  setAllNodesExpanded(true);
}

function toggleExpandAll() {
  isExpanded.value = !isExpanded.value;
  setAllNodesExpanded(isExpanded.value);
}

function toggleLinkParentChild() {
  linkParentChild.value = !linkParentChild.value;
}

function buildDeptTree(list: SystemDeptApi.DeptSimpleRespVO[]) {
  if (!Array.isArray(list)) {
    throw new TypeError($t('page.system.dept.invalidTree'));
  }
  const nodeMap = new Map<string, DeptTreeNode>();
  const roots: DeptTreeNode[] = [];

  for (const item of list) {
    if (
      typeof item !== 'object' ||
      item === null ||
      typeof item.id !== 'string' ||
      !SNOWFLAKE_ID_PATTERN.test(item.id)
    ) {
      throw new TypeError($t('page.system.dept.invalidId'));
    }
    if (typeof item.name !== 'string' || item.name.length === 0) {
      throw new TypeError($t('page.system.dept.missingName', [item.id]));
    }
    if (
      typeof item.parentId !== 'string' ||
      !SNOWFLAKE_CURSOR_PATTERN.test(item.parentId)
    ) {
      throw new TypeError($t('page.system.dept.invalidParent', [item.id]));
    }
    if (nodeMap.has(item.id)) {
      throw new Error($t('page.system.dept.duplicateId', [item.id]));
    }
    nodeMap.set(item.id, { ...item });
  }

  for (const item of list) {
    const visited = new Set<string>();
    let currentId = item.id;
    while (currentId !== '0') {
      if (visited.has(currentId)) {
        throw new Error($t('page.system.dept.cycle', [currentId]));
      }
      visited.add(currentId);
      const currentNode = nodeMap.get(currentId);
      if (currentNode === undefined) {
        throw new Error($t('page.system.dept.parentNotFound', [currentId]));
      }
      currentId = currentNode.parentId;
    }
  }

  for (const item of list) {
    const node = nodeMap.get(item.id);
    if (node === undefined) {
      throw new Error($t('page.system.dept.nodeNotFound', [item.id]));
    }

    if (item.parentId === '0') {
      roots.push(node);
      continue;
    }

    const parentNode = nodeMap.get(item.parentId);
    if (parentNode === undefined) {
      throw new Error(
        $t('page.system.dept.parentMissing', [item.id, item.parentId]),
      );
    }
    if (parentNode.children === undefined) {
      parentNode.children = [];
    }
    parentNode.children.push(node);
  }

  return roots;
}

function getCheckedDeptIds(): string[] {
  const tree = deptTreeRef.value;
  if (!tree) {
    throw new Error($t('page.system.role.treeNotReady'));
  }
  return tree.getCheckedKeys(false) as string[];
}
</script>

<template>
  <Modal class="w-1/2" :title="$t('page.system.role.dataPermission')">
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

    <div v-if="showDeptTree" class="mx-4 mb-4 grid grid-cols-[80px_1fr] gap-2">
      <div class="text-sm text-muted-foreground">
        {{ $t('page.system.role.deptScope') }}
      </div>
      <ElTree
        ref="deptTreeRef"
        v-loading="deptLoading"
        :check-strictly="isHydrating || !linkParentChild"
        :data="deptTree"
        :default-expanded-keys="expandedKeys"
        :expand-on-click-node="false"
        :props="{ children: 'children', label: 'name' }"
        class="rounded border p-3"
        node-key="id"
        render-after-expand
        show-checkbox
      />
    </div>

    <template #prepend-footer>
      <div v-if="showDeptTree" class="flex flex-auto items-center">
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
        <ElCheckbox
          :model-value="linkParentChild"
          @change="toggleLinkParentChild"
        >
          {{ $t('page.system.role.linkNodes') }}
        </ElCheckbox>
      </div>
    </template>
  </Modal>
</template>
