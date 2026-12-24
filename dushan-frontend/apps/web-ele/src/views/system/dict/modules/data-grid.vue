<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemDictDataApi } from '#/api/system/dict/data';

import { ref, watch } from 'vue';

import { confirm, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import {
  ACTION_ICON,
  StaleProxyQueryError,
  TableAction,
  useVbenVxeGrid,
} from '#/adapter/vxe-table';
import { parsePageResult } from '#/api/response';
import {
  deleteDictData,
  deleteDictDataList,
  exportDictData,
  getDictDataPage,
  getExportDictDataFields,
  updateDictDataStatus,
} from '#/api/system/dict/data';
import { useExportModal } from '#/components';
import TagPreview from '#/components/tag-preview.vue';
import { DICT_TYPE } from '#/constants/dict-types';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useDataGridColumns, useDataGridFormSchema } from '../data';
import DataForm from './data-form.vue';

const props = withDefaults(
  defineProps<{
    dictType?: string;
  }>(),
  {
    dictType: undefined,
  },
);

const operation = useSessionOperation();

const dictionary = useDictionary();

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

function handleRefresh() {
  dictionary.invalidate();
  clearSelection();
  void gridApi.query();
}

async function onExport() {
  if (gridApi.isQueryBusy()) {
    ElMessage.warning($t('page.system.dict.loading'));
    return;
  }
  if (!exportTableRef.value) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }
  const exportDictType = props.dictType;
  const fields = await getExportDictDataFields();
  const formValues = await gridApi.formApi.getValues();
  if (gridApi.isQueryBusy() || props.dictType !== exportDictType) {
    ElMessage.warning($t('page.system.dict.changed'));
    return;
  }
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.system.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportDictData,
    fileName: $t('page.system.dict.dataFileName'),
    searchParams: {
      ...formValues,
      dictType: exportDictType,
    },
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

function onCreate() {
  dataFormModalApi.setData({ dictType: props.dictType }).open();
}

function onEdit(row: SystemDictDataApi.DictDataRespVO) {
  dataFormModalApi.setData(row).open();
}

async function onDelete(row: SystemDictDataApi.DictDataRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.label]),
  });

  try {
    await deleteDictData(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.label]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: SystemDictDataApi.DictDataRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [row.label, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateDictDataStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  dictionary.invalidate();
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

async function onDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const targetIds = [...checkedIds.value];
  if (targetIds.length === 0) {
    ElMessage.warning($t('page.system.dict.selectFirst'));
    return;
  }
  if (targetIds.some((id) => !visibleRowIds.value.has(id))) {
    clearSelection();
    ElMessage.error($t('page.system.common.selectionChanged'));
    return;
  }
  await deleteDictDataList(targetIds, operation.config);
  if (!operation.isCurrent()) return;
  clearSelection();
  ElMessage.success($t('ui.actionMessage.deleteSuccess'));
  handleRefresh();
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemDictDataApi.DictDataRespVO[];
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
    columns: useDataGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          const seq = ++latestQuerySeq;
          const requestedDictType = props.dictType;
          clearSelection();
          const result = parsePageResult<SystemDictDataApi.DictDataRespVO>(
            await getDictDataPage({
              ...formValues,
              dictType: requestedDictType,
              page: page.currentPage,
              pageSize: page.pageSize,
            }),
          );
          if (seq !== latestQuerySeq || props.dictType !== requestedDictType) {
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
  } as VxeTableGridOptions<SystemDictDataApi.DictDataRespVO>,
});

watch(
  () => props.dictType,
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

    <Grid :table-title="$t('page.system.dict.entry')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.dict.entry'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:dict:create'],
              onClick: onCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['system:dict:export'],
              onClick: onExport,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:dict:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.dict.dataCount', [checkedIds.length]),
                ]),
                confirm: onDeleteBatch.bind(null, checkedIds),
              },
            },
          ]"
        />
      </template>

      <template #colorType="{ row }">
        <TagPreview
          v-if="row.colorType"
          :color-type="row.colorType"
          :text="row.colorType"
        />
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['system:dict:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['system:dict:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.label]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </div>
</template>
