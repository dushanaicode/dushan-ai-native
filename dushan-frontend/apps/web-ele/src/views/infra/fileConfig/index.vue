<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraFileConfigApi } from '#/api/infra/file-config';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteFileConfig,
  deleteFileConfigList,
  getFileConfigPage,
  testFileConfig,
  updateFileConfigMaster,
} from '#/api/infra/file-config';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import Form from './modules/form.vue';

defineOptions({ name: 'InfraFileConfig' });

const operation = useSessionOperation();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: Form,
  destroyOnClose: true,
});

const checkedIds = ref<string[]>([]);
const checkedRows = ref<InfraFileConfigApi.FileConfigRespVO[]>([]);

function toOptionalNumber(value: unknown) {
  if (value === undefined || value === null || value === '') {
    return undefined;
  }
  const numericValue = Number(value);
  return Number.isFinite(numericValue) ? numericValue : undefined;
}

function toOptionalString(value: unknown) {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmedValue = value.trim();
  return trimmedValue || undefined;
}

function normalizeSearchParams(
  values: Record<string, unknown>,
): InfraFileConfigApi.FileConfigPageReqVO {
  return {
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    name: toOptionalString(values.name),
    storage: toOptionalNumber(values.storage),
  };
}

function clearSelection() {
  checkedIds.value = [];
  checkedRows.value = [];
}

function handleRefresh() {
  clearSelection();
  gridApi.query();
}

function handleCreate() {
  formModalApi.setData(null).open();
}

function handleEdit(row: InfraFileConfigApi.FileConfigRespVO) {
  formModalApi.setData(row).open();
}

async function handleMaster(row: InfraFileConfigApi.FileConfigRespVO) {
  if (!operation.isCurrent()) return;
  if (row.master) {
    return;
  }

  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.updating', [row.name]),
  });

  try {
    await updateFileConfigMaster(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleTest(row: InfraFileConfigApi.FileConfigRespVO) {
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('page.infra.fileConfig.testing'),
  });

  try {
    await testFileConfig(row.id);
    ElMessage.success($t('page.infra.fileConfig.testSucceeded'));
  } finally {
    loading.close();
  }
}

async function handleDelete(row: InfraFileConfigApi.FileConfigRespVO) {
  if (!operation.isCurrent()) return;
  if (row.master) {
    ElMessage.warning($t('page.infra.fileConfig.cannotDeletePrimary'));
    return;
  }

  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteFileConfig(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  if (checkedRows.value.some((item) => item.master)) {
    ElMessage.warning($t('page.infra.fileConfig.cannotDeletePrimary'));
    return;
  }

  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [
      $t('page.infra.fileConfig.count', [checkedIds.value.length]),
    ]),
  });

  try {
    await deleteFileConfigList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    checkedRows.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loading.close();
  }
}

function handleSelectionChange({
  records,
}: {
  records: InfraFileConfigApi.FileConfigRespVO[];
}) {
  checkedRows.value = records;
  checkedIds.value = checkedRows.value.map((item) => item.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: handleSelectionChange,
    checkboxChange: handleSelectionChange,
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          clearSelection();
          return await getFileConfigPage({
            ...normalizeSearchParams(formValues),
            page: page.currentPage,
            pageSize: page.pageSize,
          });
        },
      },
    },
    rowConfig: {
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<InfraFileConfigApi.FileConfigRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.infra.fileConfig.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.infra.fileConfig.item'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['infra:file:config:create'],
              onClick: handleCreate,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['infra:file:config:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.infra.fileConfig.count', [checkedIds.length]),
                ]),
                confirm: handleDeleteBatch.bind(null, checkedIds),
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
              auth: ['infra:file:config:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              disabled: row.master,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:file:config:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: handleDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.infra.fileConfig.makePrimary'),
              type: 'text',
              disabled: row.master,
              auth: ['infra:file:config:update'],
              popConfirm: {
                title: $t('page.infra.fileConfig.confirmPrimary', [row.name]),
                confirm: handleMaster.bind(null, row),
              },
            },
            {
              label: $t('common.test'),
              type: 'text',
              auth: ['infra:file:config:update'],
              onClick: handleTest.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
