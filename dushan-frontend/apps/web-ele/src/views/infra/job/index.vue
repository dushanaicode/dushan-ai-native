<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraJobApi } from '#/api/infra/job';

import { ref } from 'vue';
import { useRouter } from 'vue-router';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteJob,
  deleteJobList,
  exportJob,
  getExportJobFields,
  getJobPage,
  syncJob,
  triggerJob,
  updateJobStatus,
} from '#/api/infra/job';
import { useExportModal } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import Detail from './modules/detail.vue';
import Form from './modules/form.vue';

defineOptions({ name: 'InfraJob' });

const operation = useSessionOperation();

const dictionary = useDictionary();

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
const checkedIds = ref<string[]>([]);

function toOptionalNumber(value: unknown) {
  if (value === undefined || value === null || value === '') {
    return undefined;
  }
  const numericValue = Number(value);
  return Number.isFinite(numericValue) ? numericValue : undefined;
}

function normalizeSearchParams(
  values: Record<string, unknown>,
): InfraJobApi.JobPageReqVO {
  return {
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    handlerName:
      typeof values.handlerName === 'string' ? values.handlerName : undefined,
    name: typeof values.name === 'string' ? values.name : undefined,
    status: toOptionalNumber(values.status),
  };
}

function clearSelection() {
  checkedIds.value = [];
}

function handleRefresh() {
  clearSelection();
  gridApi.query();
}

function handleCreate() {
  formModalApi.setData(null).open();
}

function handleEdit(row: InfraJobApi.JobRespVO) {
  formModalApi.setData(row).open();
}

function handleDetail(row: InfraJobApi.JobRespVO) {
  detailModalApi.setData({ id: row.id }).open();
}

function handleViewLog(row?: InfraJobApi.JobRespVO) {
  router.push({
    name: `${String(router.currentRoute.value.name)}-log`,
    query: row?.id ? { jobId: row.id } : {},
  });
}

async function handleExport() {
  if (!exportTableRef.value) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }
  const fields = await getExportJobFields();
  const formValues = await gridApi.formApi.getValues();
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportJob,
    fileName: $t('page.infra.job.exportFile'),
    searchParams: normalizeSearchParams(formValues),
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function handleDelete(row: InfraJobApi.JobRespVO) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteJob(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [
      $t('page.infra.job.count', [checkedIds.value.length]),
    ]),
  });

  try {
    await deleteJobList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleTrigger(row: InfraJobApi.JobRespVO) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('page.infra.job.running', [row.name]),
  });

  try {
    await triggerJob(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
  } finally {
    loading.close();
  }
}

async function handleSync() {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('page.infra.job.syncing'),
  });

  try {
    await syncJob(operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: InfraJobApi.JobRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.INFRA_JOB_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.infra.job.confirmStatus', [row.name, statusLabel]),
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
    await updateJobStatus(targetId, newStatus, operation.config);
    if (!operation.isCurrent()) return false;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    return true;
  } finally {
    loading.close();
  }
}

function handleRowCheckboxChange({
  records,
}: {
  records: InfraJobApi.JobRespVO[];
}) {
  checkedIds.value = records.map((item) => item.id);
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
          clearSelection();
          return await getJobPage({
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
  } as VxeTableGridOptions<InfraJobApi.JobRespVO>,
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

    <Grid :table-title="$t('page.infra.job.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [$t('page.infra.job.item')]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['infra:job:create'],
              onClick: handleCreate,
            },
            {
              label: $t('page.infra.job.sync'),
              type: 'primary',
              icon: ACTION_ICON.REFRESH,
              auth: ['infra:job:create'],
              popConfirm: {
                title: $t('page.infra.job.confirmSync'),
                confirm: handleSync,
              },
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['infra:job:export'],
              onClick: handleExport,
            },
            {
              label: $t('page.infra.job.logs'),
              type: 'primary',
              icon: ACTION_ICON.LOG,
              auth: ['infra:job:query'],
              onClick: () => handleViewLog(),
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['infra:job:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.infra.job.count', [checkedIds.length]),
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
              auth: ['infra:job:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:job:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: handleDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['infra:job:query'],
              onClick: handleDetail.bind(null, row),
            },
            {
              label: $t('page.infra.job.runOnce'),
              type: 'text',
              icon: 'lucide:circle-play',
              auth: ['infra:job:trigger'],
              popConfirm: {
                title: $t('page.infra.job.confirmRun', [row.name]),
                confirm: handleTrigger.bind(null, row),
              },
            },
            {
              label: $t('page.infra.job.logs'),
              type: 'text',
              icon: ACTION_ICON.LOG,
              auth: ['infra:job:query'],
              onClick: handleViewLog.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
