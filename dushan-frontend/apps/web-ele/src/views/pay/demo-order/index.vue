<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayDemoOrderApi } from '#/api/pay/demo-order';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  getDemoOrder,
  getDemoOrderPage,
  mockPayDemoOrder,
} from '#/api/pay/demo-order';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, label, memberWithId, money } from '../order/fields';
import { confirmed, usePayOperation } from '../order/operation';
import RefundForm from '../refund/modules/form.vue';
import {
  canMark,
  canRefund,
  useDetailSchema,
  useGridColumns,
  useGridFormSchema,
} from './data';
import FormModal from './modules/form.vue';

defineOptions({ name: 'PayDemoOrder' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:demo-order:query',
  refresh,
);

const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});
const detail = ref<PayDemoOrderApi.RespVO>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getDemoOrder(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}
const [Refund, refund] = useVbenModal({
  connectedComponent: RefundForm,
  destroyOnClose: true,
});

function mark(row: PayDemoOrderApi.RespVO) {
  return run(['pay:demo-order:mock-pay'], async () => {
    const { id, attemptId, version, orderVersion } = row;
    if (attemptId === null || !canMark(row)) return;
    if (
      !(await confirmed(
        $t('pay.confirmMock', [
          memberWithId(row.memberNickname, row.memberId),
          attemptId,
          money(row.amountFen),
        ]),
      ))
    )
      return;
    if (!can('pay:demo-order:mock-pay') || !isCurrent()) return;
    const result = await mockPayDemoOrder(
      { id, attemptId, version, orderVersion },
      config,
    );
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.orderState)]));
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayDemoOrderApi.RespVO>({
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
          getDemoOrderPage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError),
      },
    },
  } as VxeTableGridOptions<PayDemoOrderApi.RespVO>,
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
      <Refund @refresh="refresh" />
      <Grid :table-title="$t('pay.demo-order')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                label: $t('pay.newOrder'),
                type: 'primary',
                icon: ACTION_ICON.ADD,
                ifShow: can('pay:demo-order:create'),
                onClick: () => {
                  editor.open();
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
                label: $t('pay.refresh'),
                onClick: () => refresh(),
              },
              {
                type: 'text',
                label: $t('pay.mock'),
                danger: true,
                onClick: () => mark(row),
                ifShow: can('pay:demo-order:mock-pay') && canMark(row),
              },
              {
                type: 'text',
                label: $t('pay.refundCreate'),
                onClick: () => refund.setData({ demo: row }).open(),
                ifShow:
                  can('pay:refund:query', 'pay:refund:create') &&
                  canRefund(row),
                danger: true,
              },
            ]"
          />
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.demoOrderDetail')"
        :show-confirm-button="false"
        :show-cancel-button="false"
      >
        <div v-if="detail" class="space-y-3">
          <Descriptions :data="detail" />
        </div>
      </Modal>
    </template>
  </Page>
</template>
