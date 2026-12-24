<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemDeptApi } from '#/api/system/dept';
import type { SystemUserApi } from '#/api/system/user';

import { computed, ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import {
  ACTION_ICON,
  StaleProxyQueryError,
  TableAction,
  useVbenVxeGrid,
} from '#/adapter/vxe-table';
import {
  deleteUser,
  deleteUserList,
  exportUser,
  getExportUserFields,
  getUserPage,
  updateUserStatus,
} from '#/api/system/user';
import { useExportModal } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import AssignRoleForm from './modules/assign-role-form.vue';
import DeptTree from './modules/dept-tree.vue';
import UserForm from './modules/form.vue';
import ImportForm from './modules/import-form.vue';
import ResetPasswordForm from './modules/reset-password-form.vue';

defineOptions({ name: 'SystemUser' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [UserFormModal, userFormModalApi] = useVbenModal({
  connectedComponent: UserForm,
  destroyOnClose: true,
});
const [ResetPasswordFormModal, resetPasswordFormModalApi] = useVbenModal({
  connectedComponent: ResetPasswordForm,
  destroyOnClose: true,
});
const [AssignRoleFormModal, assignRoleFormModalApi] = useVbenModal({
  connectedComponent: AssignRoleForm,
  destroyOnClose: true,
});
const [ImportFormModal, importFormModalApi] = useVbenModal({
  connectedComponent: ImportForm,
  destroyOnClose: true,
});

interface CommittedListSnapshot {
  deptId: string | undefined;
  querySeq: number;
  visibleRowIds: Set<string>;
}

interface RowWriteContext {
  deptId: string | undefined;
  querySeq: number;
}

const { ExportModal } = useExportModal();
const exportTableRef = ref();
const checkedIds = ref<string[]>([]);
const committedSnapshot = ref<CommittedListSnapshot | null>(null);
const selectedDeptId = ref<string>();
const latestQuerySeq = ref(0);

const hasCommittedList = computed(() => captureRowWriteContext() !== null);

function captureRowWriteContext(): null | RowWriteContext {
  const snapshot = committedSnapshot.value;
  if (
    snapshot === null ||
    snapshot.deptId !== selectedDeptId.value ||
    snapshot.querySeq !== latestQuerySeq.value
  ) {
    return null;
  }
  return {
    deptId: snapshot.deptId,
    querySeq: snapshot.querySeq,
  };
}

function canOperateOnRowIds(
  targetIds: readonly string[],
  expectedContext?: null | RowWriteContext,
): boolean {
  if (targetIds.length === 0 || expectedContext === null) {
    return false;
  }
  const snapshot = committedSnapshot.value;
  if (snapshot === null) {
    return false;
  }
  if (
    snapshot.deptId !== selectedDeptId.value ||
    snapshot.querySeq !== latestQuerySeq.value
  ) {
    return false;
  }
  if (
    expectedContext !== undefined &&
    (expectedContext.deptId !== snapshot.deptId ||
      expectedContext.querySeq !== snapshot.querySeq)
  ) {
    return false;
  }
  return targetIds.every((id) => snapshot.visibleRowIds.has(id));
}

function isRowActionEnabled(rowId: string): boolean {
  return canOperateOnRowIds([rowId]);
}

function clearSelection() {
  checkedIds.value = [];
  if (gridApi.grid) {
    gridApi.grid.clearCheckboxRow();
    if (typeof gridApi.grid.clearCheckboxReserve === 'function') {
      gridApi.grid.clearCheckboxReserve();
    }
  }
}

function handleRefresh() {
  clearSelection();
  void gridApi.query();
}

function onCreate() {
  userFormModalApi.setData(null).open();
}

function onImport() {
  importFormModalApi.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

function onEdit(
  row: SystemUserApi.UserRespVO,
  expectedContext?: null | RowWriteContext,
) {
  if (!operation.isCurrent()) return;
  if (!canOperateOnRowIds([row.id], expectedContext)) {
    ElMessage.error($t('page.system.user.editUnavailable'));
    return;
  }
  userFormModalApi.setData(row).open();
}

function onResetPassword(
  row: SystemUserApi.UserRespVO,
  expectedContext?: null | RowWriteContext,
) {
  if (!operation.isCurrent()) return;
  if (!canOperateOnRowIds([row.id], expectedContext)) {
    ElMessage.error($t('page.system.user.resetUnavailable'));
    return;
  }
  resetPasswordFormModalApi.setData(row).open();
}

function onAssignRole(
  row: SystemUserApi.UserRespVO,
  expectedContext?: null | RowWriteContext,
) {
  if (!operation.isCurrent()) return;
  if (!canOperateOnRowIds([row.id], expectedContext)) {
    ElMessage.error($t('page.system.user.assignUnavailable'));
    return;
  }
  assignRoleFormModalApi.setData(row).open();
}

async function onDelete(
  row: SystemUserApi.UserRespVO,
  expectedContext?: null | RowWriteContext,
) {
  if (!operation.isCurrent()) return;
  if (!canOperateOnRowIds([row.id], expectedContext)) {
    clearSelection();
    ElMessage.error($t('page.system.user.deleteUnavailable'));
    return;
  }
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.username]),
  });

  try {
    await deleteUser(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.username]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onDeleteBatch(
  expectedContext: null | RowWriteContext,
  targetIds: string[],
) {
  if (!operation.isCurrent()) return;
  if (targetIds !== checkedIds.value) return;
  if (targetIds.length === 0) {
    ElMessage.warning($t('page.system.user.selectFirst'));
    return;
  }
  if (!canOperateOnRowIds(targetIds, expectedContext)) {
    clearSelection();
    ElMessage.error($t('page.system.common.selectionChanged'));
    return;
  }

  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting'),
  });

  try {
    await deleteUserList(targetIds, operation.config);
    if (!operation.isCurrent()) return;
    clearSelection();
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: SystemUserApi.UserRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const actionContext = captureRowWriteContext();
  if (!canOperateOnRowIds([targetId], actionContext)) {
    ElMessage.error($t('page.system.user.statusUnavailable'));
    return false;
  }
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [
      row.username,
      statusLabel,
    ]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  if (!canOperateOnRowIds([targetId], actionContext)) {
    ElMessage.error($t('page.system.user.statusUnavailable'));
    return false;
  }
  await updateUserStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemUserApi.UserRespVO[];
}) {
  const snapshot = committedSnapshot.value;
  if (
    snapshot === null ||
    snapshot.deptId !== selectedDeptId.value ||
    snapshot.querySeq !== latestQuerySeq.value
  ) {
    checkedIds.value = [];
    return;
  }
  checkedIds.value = records
    .map((item) => item.id)
    .filter((id) => snapshot.visibleRowIds.has(id));
}

async function handleExport() {
  if (gridApi.isQueryBusy()) {
    ElMessage.warning($t('page.system.user.loading'));
    return;
  }
  if (!exportTableRef.value) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }
  const exportDeptId = selectedDeptId.value;
  const columns = await getExportUserFields();
  const formValues = await gridApi.formApi.getValues();
  if (gridApi.isQueryBusy() || selectedDeptId.value !== exportDeptId) {
    ElMessage.warning($t('page.system.user.filterChanged'));
    return;
  }
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }
  exportModal.setData({
    columns,
    exportApi: exportUser,
    fileName: $t('page.system.user.exportFileName'),
    searchParams: {
      ...formValues,
      deptId: exportDeptId,
    },
  });
  exportModal.open();
}

async function handleDeptSelect(dept?: SystemDeptApi.DeptSimpleRespVO) {
  const nextDeptId = dept ? dept.id : undefined;
  selectedDeptId.value = nextDeptId;
  clearSelection();
  committedSnapshot.value = null;
  latestQuerySeq.value += 1;
  const result = await gridApi.reload();
  if (
    result !== undefined &&
    result.outcome === 'failed' &&
    selectedDeptId.value === nextDeptId
  ) {
    clearSelection();
    committedSnapshot.value = null;
  }
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
    wrapperClass: 'grid-cols-1 lg:grid-cols-2 2xl:grid-cols-3',
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    columns: useGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    pagerConfig: {},
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          const seq = ++latestQuerySeq.value;
          const requestedDeptId = selectedDeptId.value;
          clearSelection();
          const result = await getUserPage({
            ...formValues,
            deptId: requestedDeptId,
            page: page.currentPage,
            pageSize: page.pageSize,
          });
          if (
            seq !== latestQuerySeq.value ||
            requestedDeptId !== selectedDeptId.value
          ) {
            throw new StaleProxyQueryError();
          }
          clearSelection();
          committedSnapshot.value = {
            deptId: requestedDeptId,
            querySeq: seq,
            visibleRowIds: new Set(result.items.map((item) => item.id)),
          };
          return result;
        },
      },
    },
    rowConfig: {
      isHover: true,
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<SystemUserApi.UserRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <UserFormModal @success="handleRefresh" />
    <ResetPasswordFormModal @success="handleRefresh" />
    <AssignRoleFormModal @success="handleRefresh" />
    <ImportFormModal @success="handleRefresh" />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <div class="flex h-full gap-4">
      <div class="h-full w-64 shrink-0">
        <DeptTree @select="handleDeptSelect" />
      </div>

      <div class="min-w-0 flex-1">
        <Grid :table-title="$t('page.system.user.title')">
          <template #toolbar-tools>
            <TableAction
              :actions="[
                {
                  label: $t('ui.actionTitle.create', [
                    $t('utils.userSelect.user'),
                  ]),
                  type: 'primary',
                  icon: ACTION_ICON.ADD,
                  auth: ['system:user:create'],
                  onClick: onCreate,
                },
                {
                  label: $t('infraTools.apply'),
                  type: 'primary',
                  icon: ACTION_ICON.UPLOAD,
                  auth: ['system:user:import'],
                  onClick: onImport,
                },
                {
                  label: $t('utils.export.title'),
                  type: 'primary',
                  icon: ACTION_ICON.DOWNLOAD,
                  auth: ['system:user:export'],
                  onClick: handleExport,
                },
                {
                  label: $t('ui.actionTitle.deleteBatch'),
                  type: 'danger',
                  icon: ACTION_ICON.DELETE,
                  disabled: isEmpty(checkedIds) || !hasCommittedList,
                  auth: ['system:user:delete'],
                  popConfirm: {
                    title: $t('ui.actionMessage.deleteConfirm', [
                      $t('page.system.user.batchCount', [checkedIds.length]),
                    ]),
                    confirm: onDeleteBatch.bind(
                      null,
                      captureRowWriteContext(),
                      checkedIds,
                    ),
                  },
                },
              ]"
            />
          </template>

          <template #actions="{ row }">
            <TableAction
              :actions="[
                {
                  label: $t('common.edit'),
                  type: 'text',
                  icon: ACTION_ICON.EDIT,
                  disabled: !isRowActionEnabled(row.id),
                  auth: ['system:user:update'],
                  onClick: onEdit.bind(null, row, captureRowWriteContext()),
                },
                {
                  label: $t('common.delete'),
                  type: 'text',
                  danger: true,
                  icon: ACTION_ICON.DELETE,
                  disabled: !isRowActionEnabled(row.id),
                  auth: ['system:user:delete'],
                  popConfirm: {
                    title: $t('ui.actionMessage.deleteConfirm', [row.username]),
                    confirm: onDelete.bind(null, row, captureRowWriteContext()),
                  },
                },
              ]"
              :drop-down-actions="[
                {
                  label: $t('page.system.user.assignRole'),
                  icon: 'lucide:shield-check',
                  disabled: !isRowActionEnabled(row.id),
                  auth: ['system:permission:assign-user-role'],
                  onClick: onAssignRole.bind(
                    null,
                    row,
                    captureRowWriteContext(),
                  ),
                },
                {
                  label: $t('recovery.submit'),
                  icon: 'lucide:key-round',
                  disabled: !isRowActionEnabled(row.id),
                  auth: ['system:user:update-password'],
                  onClick: onResetPassword.bind(
                    null,
                    row,
                    captureRowWriteContext(),
                  ),
                },
              ]"
            />
          </template>
        </Grid>
      </div>
    </div>
  </Page>
</template>
