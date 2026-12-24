<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraConfigTypeApi } from '#/api/infra/config/type';

import { ref } from 'vue';

import { confirm, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteConfigType,
  deleteConfigTypeList,
  exportConfigType,
  getConfigTypePage,
  getExportConfigTypeFields,
  updateConfigTypeStatus,
} from '#/api/infra/config/type';
import { useExportModal } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useTypeGridColumns, useTypeGridFormSchema } from '../data';
import TypeForm from './type-form.vue';

const emit = defineEmits<{
  select: [typeId?: string];
}>();

const operation = useSessionOperation();

const dictionary = useDictionary();

const [TypeFormModal, typeFormModalApi] = useVbenModal({
  connectedComponent: TypeForm,
  destroyOnClose: true,
});

const { ExportModal } = useExportModal();
const exportTableRef = ref();
const checkedIds = ref<string[]>([]);
const checkedRows = ref<InfraConfigTypeApi.ConfigTypeRespVO[]>([]);

function toOptionalNumber(value: unknown) {
  if (value === undefined || value === null || value === '') {
    return undefined;
  }
  const numericValue = Number(value);
  return Number.isFinite(numericValue) ? numericValue : undefined;
}

function normalizeSearchParams(
  values: Record<string, unknown>,
): InfraConfigTypeApi.ConfigTypePageReqVO {
  return {
    code: typeof values.code === 'string' ? values.code : undefined,
    createTime: Array.isArray(values.createTime)
      ? values.createTime
      : undefined,
    module: typeof values.module === 'string' ? values.module : undefined,
    name: typeof values.name === 'string' ? values.name : undefined,
    status: toOptionalNumber(values.status),
  };
}

function handleRefresh() {
  checkedIds.value = [];
  checkedRows.value = [];
  gridApi.query();
}

function handleCreate() {
  typeFormModalApi.setData(null).open();
}

function handleEdit(row: InfraConfigTypeApi.ConfigTypeRespVO) {
  typeFormModalApi.setData(row).open();
}

async function handleExport() {
  if (!exportTableRef.value) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }
  const fields = await getExportConfigTypeFields();
  const formValues = await gridApi.formApi.getValues();
  const exportModal = exportTableRef.value;
  if (!exportModal) {
    ElMessage.error($t('page.infra.common.exportNotReady'));
    return;
  }

  exportModal.setData({
    columns: fields,
    exportApi: exportConfigType,
    fileName: $t('page.infra.config.typeExportFile'),
    searchParams: normalizeSearchParams(formValues),
  });
  exportModal.open();
}

function handleExportSuccess() {
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
}

async function handleStatusChange(
  newStatus: number,
  row: InfraConfigTypeApi.ConfigTypeRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.infra.config.confirmStatus', [row.name, statusLabel]),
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
    if (!targetId) {
      return false;
    }
    await updateConfigTypeStatus(targetId, newStatus, operation.config);
    if (!operation.isCurrent()) return false;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    return true;
  } finally {
    loading.close();
  }
}

async function handleDelete(row: InfraConfigTypeApi.ConfigTypeRespVO) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    if (!row.id) {
      return;
    }
    await deleteConfigType(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    emit('select', undefined);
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
      $t('page.infra.config.typeCount', [checkedIds.value.length]),
    ]),
  });

  try {
    await deleteConfigTypeList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    emit('select', undefined);
    handleRefresh();
  } finally {
    loading.close();
  }
}

function handleRowCheckboxChange({
  records,
}: {
  records: InfraConfigTypeApi.ConfigTypeRespVO[];
}) {
  checkedRows.value = records;
  checkedIds.value = checkedRows.value
    .map((item) => item.id)
    .filter((id): id is string => id !== null && id !== undefined);
}

function handleCellClick({
  column,
  row,
}: {
  column?: { field?: string; type?: string };
  row: InfraConfigTypeApi.ConfigTypeRespVO;
}) {
  if (column?.field === 'operation' || column?.type === 'checkbox') {
    return;
  }

  if (typeof row.id !== 'string' || row.id.trim().length === 0) {
    ElMessage.error($t('page.infra.config.missingSelectionId'));
    return;
  }

  emit('select', row.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useTypeGridFormSchema(),
    wrapperClass: 'grid-cols-1 2xl:grid-cols-2',
  },
  gridEvents: {
    cellClick: handleCellClick,
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    columns: useTypeGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getConfigTypePage({
            ...normalizeSearchParams(formValues),
            page: page.currentPage,
            pageSize: page.pageSize,
          });
        },
      },
    },
    rowConfig: {
      isCurrent: true,
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<InfraConfigTypeApi.ConfigTypeRespVO>,
});
</script>

<template>
  <div class="h-full">
    <TypeFormModal @success="handleRefresh" />
    <ExportModal ref="exportTableRef" @success="handleExportSuccess" />

    <Grid :table-title="$t('page.infra.config.type')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.infra.config.type'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['infra:config:type:create'],
              onClick: handleCreate,
            },
            {
              label: $t('ui.actionTitle.export'),
              type: 'primary',
              icon: ACTION_ICON.DOWNLOAD,
              auth: ['infra:config:type:export'],
              onClick: handleExport,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['infra:config:type:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.infra.config.typeCount', [checkedIds.length]),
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
              auth: ['infra:config:type:update'],
              onClick: handleEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['infra:config:type:delete'],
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
