<script lang="ts" setup>
import type { Tab } from './data';

import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Customer, Due } from '#/api/crm/customer';

import { computed, ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';

import {
  ElAlert,
  ElButton,
  ElInput,
  ElRadioButton,
  ElRadioGroup,
  ElTabPane,
  ElTabs,
  ElTag,
} from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getCustomerPage } from '#/api/crm/customer';
import { useRouteFilter } from '#/components/use-route-filter';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { customerColumns, customerFilter, useCrmAccess } from './data';
import CustomerDetail from './modules/detail.vue';
import FormModal from './modules/form.vue';
import Receivables from './modules/receivables.vue';

defineOptions({ name: 'CrmCustomer' });

const can = useCrmAccess();
const operation = useSessionOperation();
const receivables = ref<InstanceType<typeof Receivables>>();
const tab = ref<Tab>('pending');
const due = ref<Due>('pending');
const name = ref('');
const failed = ref(false);
const [Detail, detail] = useVbenModal({
  connectedComponent: CustomerDetail,
  destroyOnClose: true,
});
const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});

const createActions = computed(() => [
  {
    type: 'primary' as const,
    label: $t('crm.newLead'),
    auth: ['crm:customer:create'],
    onClick: () => {
      editor.setData({ kind: 'newLead' }).open();
    },
  },
]);

function show(id: string, convertNow = false) {
  detail.setData({ id, convertNow }).open();
}

const { autoLoad } = useRouteFilter(
  () => grid,
  'due',
  ['pending'],
  () => {
    tab.value = 'pending';
    due.value = 'pending';
    name.value = '';
    search();
  },
);
const [Grid, grid] = useVbenVxeGrid<Customer>({
  gridEvents: {
    cellClick: ({
      row,
      column,
    }: {
      column: { field: string };
      row: Customer;
    }) => {
      if (column.field !== 'actions') show(row.id);
    },
  },
  gridOptions: {
    columns: customerColumns(),
    height: 'auto',
    rowConfig: { keyField: 'id', isHover: true },
    proxyConfig: {
      autoLoad,
      ajax: {
        query: async ({ page }) => {
          if (tab.value === 'money') return { items: [], total: 0 };
          try {
            const result = await getCustomerPage(
              {
                ...customerFilter(tab.value, due.value, name.value),
                page: page.currentPage,
                pageSize: page.pageSize,
              },
              operation.config,
            );
            if (operation.isCurrent()) failed.value = false;
            return result;
          } catch (error) {
            if (operation.isCurrent()) failed.value = true;
            throw error;
          }
        },
      },
    },
    toolbarConfig: { refresh: true },
  } as VxeTableGridOptions<Customer>,
});

function search() {
  if (tab.value !== 'money') void grid.reload();
}
function refresh() {
  if (receivables.value) receivables.value.refresh();
  else search();
}
function created(id: string) {
  tab.value = 'LEAD';
  name.value = '';
  search();
  show(id);
}
</script>
<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!can('customer:query')"
      type="warning"
      :title="$t('crm.denied')"
      :closable="false"
    />
    <div v-else class="flex h-full min-h-0 flex-col gap-3">
      <Detail @updated="refresh" />
      <Editor @success="created" />
      <div class="bg-card rounded-lg px-5 pb-4 pt-2">
        <ElTabs v-model="tab" @tab-change="search">
          <ElTabPane
            v-for="key in ['pending', 'LEAD', 'CUSTOMER']"
            :key="key"
            :name="key"
            :label="$t(`crm.${key}`)"
          />
          <ElTabPane
            v-if="can('receivable:query')"
            name="money"
            :label="$t('crm.money')"
          />
        </ElTabs>
        <div v-if="tab !== 'money'" class="flex flex-wrap items-center gap-3">
          <ElRadioGroup v-if="tab === 'pending'" v-model="due" @change="search">
            <ElRadioButton
              v-for="key in ['pending', 'overdue', 'today', 'future']"
              :key="key"
              :value="key"
            >
              {{ $t(key === 'pending' ? 'crm.due' : `crm.${key}`) }}
            </ElRadioButton>
          </ElRadioGroup>
          <ElInput
            v-model="name"
            :maxlength="128"
            :placeholder="$t('crm.search')"
            clearable
            style="width: 220px"
            @clear="search"
            @keyup.enter="search"
          />
          <ElButton @click="search">{{ $t('crm.find') }}</ElButton>
          <TableAction v-if="failed" class="ml-auto" :actions="createActions" />
        </div>
      </div>
      <Receivables
        ref="receivables"
        v-if="tab === 'money' && can('receivable:query')"
        @show="show"
      />
      <div v-show="tab !== 'money'" class="min-h-0 flex-1">
        <ElAlert
          v-if="failed"
          type="error"
          :title="$t('crm.failure')"
          :closable="false"
        />
        <ElButton v-if="failed" class="mt-3" @click="search">
          {{ $t('crm.retry') }}
        </ElButton>
        <div v-show="!failed" class="h-full">
          <Grid :table-title="$t('crm.title')">
            <template #toolbar-tools>
              <TableAction :actions="createActions" />
            </template>
            <template #name="{ row }">
              <TableAction
                @click.stop
                :actions="[
                  {
                    type: 'text',
                    auth: ['crm:customer:query'],
                    label: row.name,
                    onClick: () => show(row.id),
                  },
                ]"
              />
            </template>
            <template #stage="{ row }">
              <ElTag :type="row.stage === 'LEAD' ? 'info' : 'success'">
                {{ $t(row.stage === 'LEAD' ? 'crm.lead' : 'crm.customer') }}
              </ElTag>
            </template>
            <template #next="{ row }">
              <span :class="{ 'text-destructive': row.due === 'overdue' }">{{
                row.nextFollowDate === null
                  ? $t('crm.unscheduled')
                  : row.nextFollowDate
              }}</span>
              <ElTag
                v-if="row.due"
                class="ml-2"
                size="small"
                :type="
                  row.due === 'overdue'
                    ? 'danger'
                    : row.due === 'today'
                      ? 'warning'
                      : 'info'
                "
              >
                {{ $t(`crm.${row.due}`) }}
              </ElTag>
            </template>
            <template #actions="{ row }">
              <TableAction
                :actions="[
                  {
                    label: $t('crm.details'),
                    type: 'text',
                    onClick: () => show(row.id),
                  },
                  {
                    label: $t('crm.convert'),
                    type: 'text',
                    ifShow: row.stage === 'LEAD' && can('customer:convert'),
                    onClick: () => show(row.id, true),
                  },
                ]"
              />
            </template>
          </Grid>
        </div>
      </div>
    </div>
  </Page>
</template>
