<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraConfigDataApi } from '#/api/infra/config/data';

import { ref, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import {
  ACTION_ICON,
  StaleProxyQueryError,
  TableAction,
  useVbenVxeGrid,
} from '#/adapter/vxe-table';
import {
  deleteConfigData,
  deleteConfigDataList,
  exportConfigData,
  getConfigDataPage,
  getExportConfigDataFields,
} from '#/api/infra/config/data';
import { parsePageResult } from '#/api/response';
import { useExportModal } from '#/components';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useDataGridColumns, useDataGridFormSchema } from '../data';
import DataForm from './data-form.vue';

const props = withDefaults(
  defineProps<{
    typeId?: string;
  }>(),
  {
    typeId: undefined,
  },
);

const operation = useSessionOperation();

const [DataFormModal, dataFormModalApi] = useVbenModal({
  connectedComponent: DataForm,
  destroyOnClose: true,
});

const { ExportModal } = useExportModal();
const exportTableRef = ref();
const checkedIds = ref<string[]>([]);
const visibleRowIds = ref<Set<string>>(new Set());
let latestQuerySeq = 0;

function clearSelection() {
  checkedIds.value = [];
  if (gridApi.grid && typeof gridApi.grid.clearCheckboxRow === 'function') {
    gridApi.grid.clearCheckboxRow();
    if (typeof gridApi.grid.clearCheckboxReserve === 'function') {
      gridApi.grid.clearCheckboxReserve();
    }
  }
}

function normalizeSearchParams(
  values: Record<string, unknown>,
  typeId = props.typeId,
): InfraConfigDataApi.ConfigDataPageReqVO {
  return {
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    module: typeof values.module === 'string' ? values.module : undefined,
    name: typeof values.name === 'string' ? values.name : undefined,
    typeId,
  };
}

function handleRefresh() {
  clearSelection();
  void gridApi.query();
}

function handleCreate() {
  if (!props.typeId) {
    ElMessage.warning($t('page.infra.config.selectTypeFirst'));
    return;
  }

  dataFormModalApi.setData({ lockTypeId: true, typeId: props.typeId }).open();
}

function handleEdit(row: InfraConfigDataApi.ConfigDataRespVO) {
  dataFormModalApi.setData(row).open();
}

async function handleExport() {
  if (gridApi.isQueryBusy()) {
    ElMessage.warning($t('page.infra.config.waitForData'));
    return;
  }
  if (!exportTableRef.value) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }
  const exportTypeId = props.typeId;
  const fields = await getExportConfigDataFields();
  const formValues = await gridApi.formApi.getValues();
  if (gridApi.isQueryBusy() || props.typeId !== exportTypeId) {
    ElMessage.warning($t('page.infra.config.typeChanged'));
    return;
  }
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportConfigData,
    fileName: $t('page.infra.config.dataExportFile'),
    searchParams: normalizeSearchParams(formValues, exportTypeId),
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function handleDelete(row: InfraConfigDataApi.ConfigDataRespVO) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteConfigData(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loading.close();
  }
}

async function handleDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const targetIds = [...checkedIds.value];
  if (targetIds.length === 0) {
    ElMessage.warning($t('page.infra.config.selectDataToDelete'));
    return;
  }
  if (targetIds.some((id) => !visibleRowIds.value.has(id))) {
    clearSelection();
    ElMessage.error($t('page.infra.config.selectionChanged'));
    return;
  }
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [
      $t('page.infra.config.dataCount', [targetIds.length]),
    ]),
  });

  try {
    await deleteConfigDataList(targetIds, operation.config);
    if (!operation.isCurrent()) return;
    clearSelection();
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loading.close();
  }
}

function handleRowCheckboxChange({
  records,
}: {
  records: InfraConfigDataApi.ConfigDataRespVO[];
}) {
  checkedIds.value = records
    .map((item) => item.id)
    .filter((id) => visibleRowIds.value.has(id));
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useDataGridFormSchema(),
    wrapperClass: 'grid-cols-1 2xl:grid-cols-2',
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    columns: useDataGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          const seq = ++latestQuerySeq;
          const requestedTypeId = props.typeId;
          clearSelection();
          const result = parsePageResult<InfraConfigDataApi.ConfigDataRespVO>(
            await getConfigDataPage({
              ...normalizeSearchParams(formValues, requestedTypeId),
              page: page.currentPage,
              pageSize: page.pageSize,
            }),
          );
          if (seq !== latestQuerySeq || props.typeId !== requestedTypeId) {
            throw new StaleProxyQueryError();
          }
          // 只有确定提交新结果时才替换可勾选行；请求失败时表格保留旧行，旧行仍可勾选
          clearSelection();
          visibleRowIds.value = new Set(result.items.map((item) => item.id));
          return result;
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
  } as VxeTableGridOptions<InfraConfigDataApi.ConfigDataRespVO>,
});

watch(
  () => props.typeId,
  () => {
    clearSelection();
    visibleRowIds.value = new Set();
    latestQuerySeq += 1;
    void gridApi.reload();
  },
);
</script>

<template>
  <div class="flex h-full flex-col">
    <DataFormModal @success="handleRefresh" />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <Grid :table-title="$t('page.infra.config.data')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.infra.config.data'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              disabled: !props.typeId,
              auth: ['infra:config:create'],
              onClick: handleCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['infra:config:export'],
              onClick: handleExport,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['infra:config:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.infra.config.dataCount', [checkedIds.length]),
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
              auth: ['infra:config:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:config:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: handleDelete.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </div>
</template>
