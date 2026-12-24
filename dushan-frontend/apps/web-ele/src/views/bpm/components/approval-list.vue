<script setup lang="ts">
import type { ListKind } from '../data';

import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { ApprovalRow } from '#/api/bpm';

import { ref } from 'vue';

import { ElAlert, ElButton } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  getCopiedPage,
  getDonePage,
  getMyApprovalPage,
  getTodoPage,
} from '#/api/bpm';
import { useRouteFilter } from '#/components/use-route-filter';
import { $t } from '#/locales';

import { useGridColumns, useGridFormSchema } from '../data';
import ApprovalDetail from '../modules/approval-detail.vue';
import { ledger, useApprovalSession } from '../operation';

defineOptions({ name: 'ApprovalList' });
const props = defineProps<{ kind: ListKind }>();
const session = useApprovalSession();
const { code, load, keyField } = {
  cc: { code: 'bpm:cc:query', load: getCopiedPage, keyField: 'ccId' },
  done: { code: 'bpm:task:done', load: getDonePage, keyField: 'taskId' },
  mine: {
    code: 'bpm:instance:query',
    load: getMyApprovalPage,
    keyField: 'instanceId',
  },
  todo: { code: 'bpm:task:todo', load: getTodoPage, keyField: 'taskId' },
}[props.kind];
const visible = ref(false);
const instanceId = ref('');
const failed = ref(false);

function show(row: ApprovalRow) {
  instanceId.value = row.instanceId;
  visible.value = true;
}

async function showAllTodos() {
  await grid.formApi.resetForm();
  await grid.formApi.submitForm();
}

const { autoLoad } = useRouteFilter(
  () => grid,
  'todo',
  props.kind === 'todo' ? ['all'] : [],
  showAllTodos,
);
const [Grid, grid] = useVbenVxeGrid<ApprovalRow>({
  formOptions: {
    schema: useGridFormSchema(props.kind),
    commonConfig: { labelWidth: 126 },
  },
  gridOptions: {
    height: 'auto',
    keepSource: true,
    columns: useGridColumns(props.kind),
    rowConfig: { keyField },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      autoLoad,
      ajax: {
        query: async ({ page }, filters) => {
          try {
            const result = await load(
              { ...filters, page: page.currentPage, pageSize: page.pageSize },
              session.config,
            );
            if (session.isCurrent()) failed.value = false;
            return result;
          } catch (error) {
            if (session.isCurrent()) failed.value = true;
            throw error;
          }
        },
      },
    },
  } as VxeTableGridOptions<ApprovalRow>,
});
</script>
<template>
  <ElAlert
    v-if="!session.can(...ledger, code)"
    type="warning"
    :closable="false"
    :title="$t('bpm.denied')"
  />
  <template v-else>
    <ElAlert
      v-if="failed"
      type="error"
      :closable="false"
      :title="$t('bpm.failure')"
    >
      <ElButton class="mt-2" @click="grid.query()">
        {{ $t('bpm.reload') }}
      </ElButton>
    </ElAlert>
    <div v-show="!failed" :inert="visible" class="h-full">
      <Grid :table-title="$t(`bpm.${kind}`)">
        <template #actions="{ row }">
          <TableAction
            :actions="[
              { type: 'text', label: $t('bpm.view'), onClick: () => show(row) },
            ]"
          />
        </template>
      </Grid>
    </div>
    <ApprovalDetail
      v-model:visible="visible"
      :instance-id="instanceId"
      @changed="grid.query()"
    />
  </template>
</template>
