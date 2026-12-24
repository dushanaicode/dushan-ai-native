<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayChannelApi } from '#/api/pay/channel';
import type { Product } from '#/api/pay/types';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  getChannel,
  getChannelPage,
  updateChannelStatus,
} from '#/api/pay/channel';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, label } from '../order/fields';
import { confirmed, usePayOperation } from '../order/operation';
import { useDetailSchema, useGridColumns, useGridFormSchema } from './data';
import FormModal from './modules/form.vue';

defineOptions({ name: 'PayChannel' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:channel:query',
  refresh,
);
const products = ref<Product[]>([]);
const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});
const detail = ref<PayChannelApi.RespVO>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getChannel(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}

function toggle(row: PayChannelApi.RespVO) {
  const { id, version } = row;
  const status = row.status === 1 ? 0 : 1;
  return run(['pay:channel:update-status'], async () => {
    if (
      !(await confirmed($t('pay.toggle', [label(row.product), label(status)])))
    )
      return;
    if (!can('pay:channel:update-status') || !isCurrent()) return;
    await updateChannelStatus({ id, status, version }, config);
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayChannelApi.RespVO>({
  formOptions: {
    schema: useGridFormSchema(products),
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
        query: async ({ page }, filters) => {
          const result = await getChannelPage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError);
          if (isCurrent()) products.value = result.availableProducts;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<PayChannelApi.RespVO>,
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

      <Grid :table-title="$t('pay.channel')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                label: $t('pay.bind'),
                type: 'primary',
                icon: ACTION_ICON.ADD,
                ifShow: can('pay:channel:create', 'pay:app:query'),
                disabled: products.length === 0,
                onClick: () => {
                  editor.setData({ row: null, products }).open();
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
                label: $t('pay.rotate'),
                onClick: () => editor.setData({ row, products }).open(),
                ifShow: can('pay:channel:update', 'pay:app:query'),
              },
              {
                type: 'text',
                label: row.status === 1 ? $t('pay.disable') : $t('pay.enable'),
                onClick: () => toggle(row),
                ifShow: can('pay:channel:update-status'),
                danger: row.status === 1,
              },
            ]"
          />
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.channelDetail')"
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
