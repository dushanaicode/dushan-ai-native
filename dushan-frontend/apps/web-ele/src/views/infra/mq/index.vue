<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraMqApi } from '#/api/infra/mq';

import { ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getErrorMessage } from '#/api/error-feedback';
import {
  deleteMq,
  exportMq,
  getExportMqFields,
  getMqPage,
} from '#/api/infra/mq';
import { useExportModal } from '#/components';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import Detail from './modules/detail.vue';
import Form from './modules/form.vue';

defineOptions({ name: 'InfraMq' });

const operation = useSessionOperation();

const router = useRouter();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: Form,
  destroyOnClose: true,
});

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: Detail,
  destroyOnClose: true,
});

const { ExportModal } = useExportModal();
const exportTableRef = ref();
const checkedRows = ref<InfraMqApi.MqRespVO[]>([]);
const checkedIds = ref<string[]>([]);

function normalizeSearchParams(
  values: Record<string, unknown>,
): InfraMqApi.MqPageReqVO {
  return {
    consumer: toOptionalString(values.consumer),
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    topic: toOptionalString(values.topic),
  };
}

function toOptionalString(value: unknown) {
  return typeof value === 'string' && value ? value : undefined;
}

function clearSelection() {
  checkedRows.value = [];
  checkedIds.value = [];
  if (gridApi.grid) {
    if (typeof gridApi.grid.clearCheckboxRow === 'function') {
      gridApi.grid.clearCheckboxRow();
    }
    if (typeof gridApi.grid.clearCheckboxReserve === 'function') {
      gridApi.grid.clearCheckboxReserve();
    }
  }
}

function handleRefresh() {
  clearSelection();
  gridApi.query();
}

function handleCreate() {
  formModalApi.setData(null).open();
}

function handleEdit(row: InfraMqApi.MqRespVO) {
  formModalApi.setData(row).open();
}

function handleDetail(row: InfraMqApi.MqRespVO) {
  detailModalApi.setData({ id: row.id }).open();
}

function handleViewLog(row?: InfraMqApi.MqRespVO) {
  router.push({
    name: `${String(router.currentRoute.value.name)}-log`,
    query: row?.consumer ? { consumer: row.consumer } : {},
  });
}

async function handleExport() {
  if (!exportTableRef.value) {
    ElMessage.error($t('page.infra.mq.exportNotReady'));
    return;
  }
  const fields = await getExportMqFields();
  const formValues = await gridApi.formApi.getValues();
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.infra.mq.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportMq,
    fileName: $t('page.infra.mq.exportFile'),
    searchParams: normalizeSearchParams(formValues),
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function handleDelete(row: InfraMqApi.MqRespVO) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.topic]),
  });

  try {
    await deleteMq(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.topic]));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleDeleteBatch(selection: InfraMqApi.MqRespVO[]) {
  if (!operation.isCurrent() || selection !== checkedRows.value) return;
  const targets = [...checkedRows.value];
  if (targets.length === 0) {
    return;
  }

  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [
      $t('page.infra.mq.count', [targets.length]),
    ]),
  });

  const succeeded: InfraMqApi.MqRespVO[] = [];
  const failed: Array<{ item: InfraMqApi.MqRespVO; reason: string }> = [];

  try {
    for (const item of targets) {
      try {
        await deleteMq(item.id, operation.config);
        if (!operation.isCurrent()) return;
        succeeded.push(item);
      } catch (error) {
        if (!operation.isCurrent()) return;
        failed.push({
          item,
          reason: getErrorMessage(error, $t('page.infra.mq.deleteFailed')),
        });
      }
    }

    clearSelection();
    gridApi.query();

    if (failed.length === 0) {
      ElMessage.success($t('page.infra.mq.deleted', [succeeded.length]));
      return;
    }

    const failedDetail = failed
      .map((entry) =>
        $t('page.infra.mq.failedItem', [
          entry.item.topic || entry.item.id,
          entry.reason,
        ]),
      )
      .join($t('page.infra.common.errorSeparator'));

    if (succeeded.length === 0) {
      ElMessage.error(
        $t('page.infra.mq.batchFailed', [failed.length, failedDetail]),
      );
      return;
    }

    ElMessage.warning(
      $t('page.infra.mq.batchPartial', [
        succeeded.length,
        failed.length,
        failedDetail,
      ]),
    );
  } finally {
    loading.close();
  }
}

function handleRowCheckboxChange({
  records,
}: {
  records: InfraMqApi.MqRespVO[];
}) {
  checkedRows.value = records;
  checkedIds.value = records.map((item) => item.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    checkboxConfig: {
      highlight: true,
    },
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getMqPage({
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
  } as VxeTableGridOptions<InfraMqApi.MqRespVO>,
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />
    <DetailModal />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <Grid :table-title="$t('page.infra.mq.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [$t('page.infra.mq.item')]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['infra:mq:create'],
              onClick: handleCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['infra:mq:export'],
              onClick: handleExport,
            },
            {
              label: $t('page.infra.mq.logs'),
              type: 'primary',
              icon: ACTION_ICON.LOG,
              auth: ['infra:mq:log:query'],
              onClick: () => handleViewLog(),
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: checkedIds.length === 0,
              auth: ['infra:mq:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.infra.mq.count', [checkedIds.length]),
                ]),
                confirm: handleDeleteBatch.bind(null, checkedRows),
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
              auth: ['infra:mq:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:mq:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.topic]),
                confirm: handleDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['infra:mq:query'],
              onClick: handleDetail.bind(null, row),
            },
            {
              label: $t('page.infra.mq.logs'),
              type: 'text',
              icon: ACTION_ICON.LOG,
              auth: ['infra:mq:log:query'],
              onClick: handleViewLog.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
