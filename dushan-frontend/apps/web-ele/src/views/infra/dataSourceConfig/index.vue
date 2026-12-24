<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraDataSourceConfigApi } from '#/api/infra/data-source-config';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteDataSourceConfig,
  exportDataSourceConfig,
  getDataSourceConfigPage,
  getExportDataSourceConfigFields,
  testDataSourceConfig,
  updateDataSourceConfigStatus,
} from '#/api/infra/data-source-config';
import { useExportModal } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import Form from './modules/form.vue';

defineOptions({ name: 'InfraDataSourceConfig' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: Form,
  destroyOnClose: true,
});

const { ExportModal } = useExportModal();
const exportTableRef = ref();

function normalizeSearchParams(
  values: Record<string, unknown>,
): InfraDataSourceConfigApi.DataSourceConfigPageReqVO {
  return {
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    dbType: toOptionalString(values.dbType),
    name: toOptionalString(values.name),
    sourceType: toOptionalNumber(values.sourceType),
    status: toOptionalNumber(values.status),
  };
}

function toOptionalString(value: unknown) {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmedValue = value.trim();
  return trimmedValue || undefined;
}

function toOptionalNumber(value: unknown) {
  if (value === undefined || value === null || value === '') {
    return undefined;
  }
  const numericValue = Number(value);
  return Number.isFinite(numericValue) ? numericValue : undefined;
}

function handleRefresh() {
  gridApi.query();
}

function handleCreate() {
  formModalApi.setData(null).open();
}

function handleEdit(row: InfraDataSourceConfigApi.DataSourceConfigRespVO) {
  formModalApi.setData(row).open();
}

async function handleExport() {
  if (!exportTableRef.value) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }
  const fields = await getExportDataSourceConfigFields();
  const formValues = await gridApi.formApi.getValues();
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportDataSourceConfig,
    fileName: $t('page.infra.dataSourceConfig.exportFile'),
    searchParams: normalizeSearchParams(formValues),
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function handleDelete(
  row: InfraDataSourceConfigApi.DataSourceConfigRespVO,
) {
  if (!operation.isCurrent()) return;
  if (row.isDefault) {
    ElMessage.warning($t('page.infra.dataSourceConfig.cannotDeleteDefault'));
    return;
  }

  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteDataSourceConfig(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleTestConnection(
  row: InfraDataSourceConfigApi.DataSourceConfigRespVO,
) {
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('page.infra.dataSourceConfig.testing', [row.name]),
  });

  try {
    const result = await testDataSourceConfig(row.id);
    if (result.success) {
      ElMessage.success(
        result.message || $t('page.infra.dataSourceConfig.testSucceeded'),
      );
    } else {
      ElMessage.error(result.message);
    }
  } finally {
    loading.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: InfraDataSourceConfigApi.DataSourceConfigRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  if (row.isDefault && newStatus === SwitchStatus.DISABLED) {
    ElMessage.warning($t('page.infra.dataSourceConfig.cannotDisableDefault'));
    return false;
  }

  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.infra.dataSourceConfig.confirmStatus', [
      row.name,
      statusLabel,
    ]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.updating', [row.name]),
  });
  try {
    await updateDataSourceConfigStatus(targetId, newStatus, operation.config);
    if (!operation.isCurrent()) return false;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    return true;
  } finally {
    loading.close();
  }
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    columns: useGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getDataSourceConfigPage({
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
  } as VxeTableGridOptions<InfraDataSourceConfigApi.DataSourceConfigRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <Grid :table-title="$t('page.infra.dataSourceConfig.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.infra.dataSourceConfig.dataSource'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['infra:data-source:create'],
              onClick: handleCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['infra:data-source:export'],
              onClick: handleExport,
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
              auth: ['infra:data-source:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:data-source:delete'],
              disabled: row.isDefault,
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: handleDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('common.test'),
              type: 'text',
              icon: 'lucide:test-tube-diagonal',
              auth: ['infra:data-source:query'],
              onClick: handleTestConnection.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
