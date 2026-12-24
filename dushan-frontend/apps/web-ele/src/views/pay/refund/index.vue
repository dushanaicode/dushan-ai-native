<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayRefundApi } from '#/api/pay/refund';

import { ref } from 'vue';
import { RouterLink } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  getRefund,
  getRefundPage,
  retryRefund,
  syncRefund,
} from '#/api/pay/refund';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import {
  demoAppId,
  descriptionProps,
  label,
  tradeAppId,
} from '../order/fields';
import { confirmed, usePayOperation } from '../order/operation';
import { useDetailSchema, useGridColumns, useGridFormSchema } from './data';
import FormModal from './modules/form.vue';

defineOptions({ name: 'PayRefund' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:refund:query',
  refresh,
);

const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});
const detail = ref<PayRefundApi.RespVO>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getRefund(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}

function sync({ id, version }: PayRefundApi.RespVO) {
  return run(['pay:refund:sync'], async () => {
    const result = await syncRefund({ id, version }, config);
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

function retry(row: PayRefundApi.RespVO) {
  if (row.appId !== demoAppId) return;
  const { id, version } = row;
  return run(['pay:refund:retry'], async () => {
    if (!(await confirmed($t('pay.confirmRetry', [row.outRefundNo])))) return;
    if (!can('pay:refund:retry') || !isCurrent()) return;
    const result = await retryRefund({ id, version }, config);
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayRefundApi.RespVO>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 124 },
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      ajax: {
        query: ({ page }, filters) =>
          getRefundPage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError),
      },
    },
  } as VxeTableGridOptions<PayRefundApi.RespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!can()"
      type="warning"
      :title="$t('pay.denied')"
      :closable="false"
    />
    <template v-else>
      <Editor @refresh="refresh" />

      <Grid :table-title="$t('pay.refund')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                label: $t('pay.demoRefund'),
                type: 'primary',
                ifShow: can('pay:refund:create', 'pay:order:query'),
                onClick: () => {
                  editor.setData({ demo: null }).open();
                },
              },
            ]"
          />
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('pay.detail'),
                onClick: () => show(row.id),
              },
              {
                type: 'text',
                label: $t('pay.refundSync'),
                onClick: () => sync(row),
                ifShow:
                  can('pay:refund:sync') &&
                  ['PROCESSING', 'UNKNOWN', 'SENDING', 'PREPARED'].includes(
                    row.state,
                  ),
              },
              {
                type: 'text',
                label: $t('pay.retry'),
                onClick: () => retry(row),
                ifShow:
                  row.appId === demoAppId &&
                  can('pay:refund:retry') &&
                  row.state === 'FAILED',
                danger: true,
              },
            ]"
          />
          <template v-if="row.appId === tradeAppId">
            <RouterLink
              v-if="can('trade:order:query', 'trade:refund:query')"
              class="ml-2 text-primary underline"
              :to="{
                path: '/trade/refund',
                query: { bizRefundNo: row.bizRefundNo },
              }"
            >
              {{ $t('pay.tradeRefund') }}
            </RouterLink>
            <span v-else class="ml-2 text-muted-foreground">{{
              $t('pay.tradeRefund')
            }}</span>
          </template>
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.refundDetail')"
        :show-confirm-button="false"
        :show-cancel-button="false"
      >
        <div v-if="detail" class="flex flex-col gap-3">
          <ElAlert
            v-if="detail.appId === tradeAppId"
            type="info"
            :closable="false"
            :title="$t('pay.tradeRefundHelp')"
          />
          <Descriptions :data="detail" />
        </div>
      </Modal>
    </template>
  </Page>
</template>
