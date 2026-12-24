<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Refund } from '#/api/trade';

import { useRoute } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getRefund, getRefundPage, refundStates } from '#/api/trade';
import { useRouteFilter } from '#/components/use-route-filter';
import { $t } from '#/locales';

import { filters, refundColumns } from '../data';
import { refundActions, useTradeDetail } from '../operation';
import Detail from './modules/detail.vue';

defineOptions({ name: 'TradeRefund' });
const route = useRoute();
const trade = useTradeDetail(
  ['trade:order:query', 'trade:refund:query'],
  getRefund,
  (row, _userId, can) => refundActions(row, can),
  () => void grid.query(),
);

const { action, busy, config, onError, readable } = trade;
const [DetailModal, modal] = useVbenModal({
  connectedComponent: Detail,
  destroyOnClose: true,
});

async function show(id: string) {
  if (action.value || busy.value || !readable.value) return;
  modal.open();
  await trade.show(id);
}

const { autoLoad } = useRouteFilter(() => grid, 'state', refundStates);
const [Grid, grid] = useVbenVxeGrid<Refund>({
  formOptions: {
    schema: filters(true, route.query.bizRefundNo),
    commonConfig: { labelWidth: 116 },
  },
  gridOptions: {
    columns: refundColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      autoLoad,
      ajax: {
        query: ({ page }, params) =>
          getRefundPage(
            { ...params, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onError),
      },
    },
  } as VxeTableGridOptions<Refund>,
});
</script>
<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!readable"
      type="warning"
      :title="$t('pay.denied')"
      :closable="false"
      show-icon
    />
    <template v-else>
      <Grid :table-title="$t('trade.refund')">
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('pay.detail'),
                auth: ['trade:order:query', 'trade:refund:query'],
                disabled: busy || !!action,
                onClick: () => show(row.id),
              },
            ]"
          />
        </template>
      </Grid>
      <DetailModal :trade="trade" @refresh="show" />
    </template>
  </Page>
</template>
