<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemRoleApi } from '#/api/system/role';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteRole,
  deleteRoleList,
  exportRole,
  getExportRoleFields,
  getRolePage,
  updateRoleStatus,
} from '#/api/system/role';
import { useExportModal } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { isSuperAdminRole, useGridColumns, useGridFormSchema } from './data';
import AssignDataPermissionForm from './modules/assign-data-permission-form.vue';
import AssignMenuForm from './modules/assign-menu-form.vue';
import RoleForm from './modules/form.vue';

defineOptions({ name: 'SystemRole' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [RoleFormModal, roleFormModalApi] = useVbenModal({
  connectedComponent: RoleForm,
  destroyOnClose: true,
});
const [AssignDataPermissionFormModal, assignDataPermissionFormModalApi] =
  useVbenModal({
    connectedComponent: AssignDataPermissionForm,
    destroyOnClose: true,
  });
const [AssignMenuFormModal, assignMenuFormModalApi] = useVbenModal({
  connectedComponent: AssignMenuForm,
  destroyOnClose: true,
});

const { ExportModal } = useExportModal();
const exportTableRef = ref();
const checkedIds = ref<string[]>([]);

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  roleFormModalApi.setData(null).open();
}

function onEdit(row: SystemRoleApi.RoleRespVO) {
  if (isSuperAdminRole(row)) {
    ElMessage.info($t('page.system.role.superAdminReadonly'));
    return;
  }
  roleFormModalApi.setData(row).open();
}

function onAssignDataPermission(row: SystemRoleApi.RoleRespVO) {
  if (isSuperAdminRole(row)) {
    ElMessage.info($t('page.system.role.superAdminReadonly'));
    return;
  }
  assignDataPermissionFormModalApi.setData(row).open();
}

function onAssignMenu(row: SystemRoleApi.RoleRespVO) {
  if (isSuperAdminRole(row)) {
    ElMessage.info($t('page.system.role.superAdminReadonly'));
    return;
  }
  assignMenuFormModalApi.setData(row).open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function onExport() {
  if (!exportTableRef.value) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }
  const fields = await getExportRoleFields();
  const formValues = await gridApi.formApi.getValues();
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportRole,
    fileName: $t('page.system.role.exportFileName'),
    searchParams: formValues,
  });
  exportModal.open();
}

async function onDelete(row: SystemRoleApi.RoleRespVO) {
  if (!operation.isCurrent()) return;
  if (isSuperAdminRole(row)) {
    ElMessage.info($t('page.system.role.superAdminReadonly'));
    return;
  }
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteRole(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting'),
  });

  try {
    await deleteRoleList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: SystemRoleApi.RoleRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  if (isSuperAdminRole(row)) {
    ElMessage.info($t('page.system.role.superAdminReadonly'));
    return false;
  }
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [row.name, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateRoleStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemRoleApi.RoleRespVO[];
}) {
  checkedIds.value = records
    .filter((item) => !isSuperAdminRole(item))
    .map((item) => item.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    checkboxConfig: {
      checkMethod: ({ row }) => !isSuperAdminRole(row),
    },
    columns: useGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    pagerConfig: {},
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getRolePage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          });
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
  } as VxeTableGridOptions<SystemRoleApi.RoleRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <RoleFormModal @success="handleRefresh" />
    <AssignDataPermissionFormModal @success="handleRefresh" />
    <AssignMenuFormModal @success="handleRefresh" />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <Grid :table-title="$t('page.system.role.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.role.entity'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:permission:role:create'],
              onClick: onCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['system:permission:role:export'],
              onClick: onExport,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:permission:role:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.role.batchCount', [checkedIds.length]),
                ]),
                confirm: onDeleteBatch.bind(null, checkedIds),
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
              disabled: isSuperAdminRole(row),
              tooltip: isSuperAdminRole(row)
                ? $t('page.system.role.superAdminReadonly')
                : undefined,
              auth: ['system:permission:role:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              disabled: isSuperAdminRole(row),
              tooltip: isSuperAdminRole(row)
                ? $t('page.system.role.superAdminReadonly')
                : undefined,
              auth: ['system:permission:role:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.system.role.dataPermission'),
              icon: 'lucide:database',
              disabled: isSuperAdminRole(row),
              auth: ['system:permission:assign-role-data-scope'],
              onClick: onAssignDataPermission.bind(null, row),
            },
            {
              label: $t('page.system.role.menuPermission'),
              icon: 'lucide:shield-check',
              disabled: isSuperAdminRole(row),
              auth: ['system:permission:assign-role-menu'],
              onClick: onAssignMenu.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
