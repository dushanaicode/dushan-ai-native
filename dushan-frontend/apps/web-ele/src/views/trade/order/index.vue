<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Order } from '#/api/trade';

import { useRoute } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getOrder, getOrderPage, orderStates } from '#/api/trade';
import { useRouteFilter } from '#/components/use-route-filter';
import { $t } from '#/locales';

import { filters, orderColumns } from '../data';
import { orderActions, useTradeDetail } from '../operation';
import Detail from './modules/detail.vue';

defineOptions({ name: 'TradeOrder' });
const route = useRoute();
const trade = useTradeDetail(
  ['trade:order:query'],
  getOrder,
  orderActions,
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

const { autoLoad } = useRouteFilter(() => grid, 'state', orderStates);
const [Grid, grid] = useVbenVxeGrid<Order>({
  formOptions: {
    schema: filters(false, route.query.orderNo),
    commonConfig: { labelWidth: 116 },
  },
  gridOptions: {
    columns: orderColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      autoLoad,
      ajax: {
        query: ({ page }, params) =>
          getOrderPage(
            { ...params, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onError),
      },
    },
  } as VxeTableGridOptions<Order>,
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
      <Grid :table-title="$t('trade.order')">
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('pay.detail'),
                auth: ['trade:order:query'],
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
