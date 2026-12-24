<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayOrderApi } from '#/api/pay/order';

import { ref } from 'vue';
import { RouterLink } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElMessage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  closeOrder,
  getOrder,
  getOrderPage,
  mockPay,
  syncOrder,
} from '#/api/pay/order';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import {
  useAttemptSchema,
  useDetailSchema,
  useGridColumns,
  useGridFormSchema,
  useReceiptSchema,
  useRefundSchema,
} from './data';
import {
  demoAppId,
  descriptionProps,
  label,
  memberWithId,
  mockAttempt,
  money,
  tradeAppId,
} from './fields';
import { confirmed, usePayOperation } from './operation';

defineOptions({ name: 'PayOrder' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:order:query',
  refresh,
);

const detail = ref<PayOrderApi.Detail>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});
const [AttemptInfo] = useDescription({
  componentProps: descriptionProps(),
  schema: useAttemptSchema(),
});
const [ReceiptInfo] = useDescription({
  componentProps: descriptionProps(),
  schema: useReceiptSchema(),
});
const [RefundInfo] = useDescription({
  componentProps: descriptionProps(),
  schema: useRefundSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getOrder(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}

function sync({ id, version }: PayOrderApi.RespVO) {
  return run(['pay:order:sync'], async () => {
    const result = await syncOrder({ id, version }, config);
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

function mark(row: PayOrderApi.Detail) {
  return run(['pay:order:mock-pay'], async () => {
    const attempt = mockAttempt(row);
    if (
      !attempt ||
      !(await confirmed(
        $t('pay.confirmMock', [
          memberWithId(row.memberNickname, row.memberId),
          attempt.id,
          money(row.amountFen),
        ]),
      ))
    )
      return;
    if (!isCurrent() || !can('pay:order:mock-pay') || !mockAttempt(row)) return;
    modal.close();
    const result = await mockPay(
      { id: row.id, version: row.version, attemptId: attempt.id },
      config,
    );
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

function requestClose(row: PayOrderApi.RespVO) {
  if (row.appId !== demoAppId) return;
  const { id, version } = row;
  return run(['pay:order:close'], async () => {
    if (!(await confirmed($t('pay.confirmClose', [id])))) return;
    if (!can('pay:order:close') || !isCurrent()) return;
    const result = await closeOrder({ id, version }, config);
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayOrderApi.RespVO>({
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
          getOrderPage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError),
      },
    },
  } as VxeTableGridOptions<PayOrderApi.RespVO>,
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
      <Grid :table-title="$t('pay.order')">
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
                label: $t('pay.sync'),
                onClick: () => sync(row),
                ifShow:
                  can('pay:order:sync') &&
                  ['OPEN', 'CLOSING'].includes(row.state),
              },
              {
                type: 'text',
                label: $t('pay.close'),
                onClick: () => requestClose(row),
                ifShow:
                  row.appId === demoAppId &&
                  can('pay:order:close') &&
                  row.state === 'OPEN' &&
                  !row.reviewRequired,
                danger: true,
              },
            ]"
          />
          <template v-if="row.appId === tradeAppId">
            <RouterLink
              v-if="can('trade:order:query')"
              class="ml-2 text-primary underline"
              :to="{ path: '/trade/order', query: { orderNo: row.bizNo } }"
            >
              {{ $t('pay.tradeOrder') }}
            </RouterLink>
            <span v-else class="ml-2 text-muted-foreground">{{
              $t('pay.tradeOrder')
            }}</span>
          </template>
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.orderDetail')"
        :show-confirm-button="false"
        :show-cancel-button="false"
      >
        <div v-if="detail" class="flex flex-col gap-3">
          <ElAlert
            v-if="detail.appId === tradeAppId"
            type="info"
            :closable="false"
            :title="$t('pay.tradeOrderHelp')"
          />
          <Descriptions :data="detail" />
          <h3 class="text-base font-medium">{{ $t('pay.timeline') }}</h3>
          <AttemptInfo
            v-for="item in detail.attempts"
            :key="item.id"
            :data="item"
          />
          <p v-if="detail.attempts.length === 0" class="text-muted-foreground">
            {{ $t('pay.empty') }}
          </p>
          <h3 class="text-base font-medium">{{ $t('pay.receipts') }}</h3>
          <ReceiptInfo
            v-for="item in detail.receipts"
            :key="item.id"
            :data="item"
          />
          <p v-if="detail.receipts.length === 0" class="text-muted-foreground">
            {{ $t('pay.empty') }}
          </p>
          <h3 class="text-base font-medium">{{ $t('pay.refund') }}</h3>
          <RefundInfo v-if="detail.refund" :data="detail.refund" />
          <p v-else class="text-muted-foreground">{{ $t('pay.empty') }}</p>
        </div>
        <template
          v-if="detail && can('pay:order:mock-pay') && mockAttempt(detail)"
          #footer
        >
          <ElButton type="danger" @click="mark(detail)">
            {{ $t('pay.mock') }}
          </ElButton>
        </template>
      </Modal>
    </template>
  </Page>
</template>
