<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraCodegenApi } from '#/api/infra/codegen';

import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { createCodegenList, getSchemaTableList } from '#/api/infra/codegen';
import { parseListResult } from '#/api/response';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useImportTableColumns, useImportTableFormSchema } from '../data';

defineOptions({ name: 'InfraCodegenImportTable' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const selectedTableNames = ref<string[]>([]);
const noDataSource = ref(false);

const importTableFormSchema = useImportTableFormSchema().map((item) => {
  if (item.fieldName !== 'dataSourceConfigId') {
    return item;
  }
  const componentProps =
    typeof item.componentProps === 'object' && item.componentProps !== null
      ? item.componentProps
      : {};
  return {
    ...item,
    componentProps: {
      ...componentProps,
      afterFetch: (data: unknown) => {
        noDataSource.value = Array.isArray(data) && data.length === 0;
        return data;
      },
    },
  };
});

function toOptionalString(value: unknown) {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmedValue = value.trim();
  return trimmedValue || undefined;
}

function handleSelectionChange({
  records,
}: {
  records: InfraCodegenApi.DatabaseTableRespVO[];
}) {
  selectedTableNames.value = records.map((item) => item.name);
}

function clearSelectedTables() {
  selectedTableNames.value = [];
  gridApi.grid.clearCheckboxRow();
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: importTableFormSchema,
    submitOnChange: true,
  },
  gridEvents: {
    checkboxAll: handleSelectionChange,
    checkboxChange: handleSelectionChange,
  },
  gridOptions: {
    columns: useImportTableColumns(),
    height: 420,
    keepSource: true,
    pagerConfig: {
      enabled: false,
    },
    proxyConfig: {
      ajax: {
        query: async (_params, formValues) => {
          clearSelectedTables();
          const dataSourceConfigId = toOptionalString(
            formValues.dataSourceConfigId,
          );

          if (!dataSourceConfigId) {
            return [];
          }

          return parseListResult<InfraCodegenApi.DatabaseTableRespVO>(
            await getSchemaTableList({
              dataSourceConfigId,
              tableComment: toOptionalString(formValues.tableComment),
              tableName: toOptionalString(formValues.tableName),
            }),
          );
        },
      },
    },
    rowConfig: {
      keyField: 'name',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<InfraCodegenApi.DatabaseTableRespVO>,
});

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    const tableNames = [...selectedTableNames.value];
    const values = await gridApi.formApi.getValues();
    if (!isCurrent()) return;
    const dataSourceConfigId = toOptionalString(values.dataSourceConfigId);
    if (!dataSourceConfigId) {
      ElMessage.warning($t('infraTools.codegen.selectSource'));
      return;
    }

    if (isEmpty(tableNames)) {
      ElMessage.warning($t('infraTools.codegen.selectTables'));
      return;
    }

    modalApi.lock();
    try {
      await createCodegenList(
        {
          dataSourceConfigId,
          tableNames,
        },
        operation.config,
      );
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      selectedTableNames.value = [];
      await gridApi.formApi.resetForm();
      return;
    }

    selectedTableNames.value = [];
    await nextTick();
    if (!isCurrent()) return;
    await gridApi.query();
  },
});
</script>

<template>
  <Modal class="w-3/5" :title="$t('infraTools.codegen.importTitle')">
    <ElAlert
      v-if="noDataSource"
      class="mb-4"
      :closable="false"
      show-icon
      :title="$t('infraTools.codegen.noSources')"
      type="warning"
    />
    <Grid :table-title="$t('infraTools.codegen.databaseTables')" />
  </Modal>
</template>
