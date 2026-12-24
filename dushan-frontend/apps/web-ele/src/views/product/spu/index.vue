<script setup lang="ts">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SpuRow } from '#/api/product/spu';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElImage, ElTag } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { formatFen } from '#/api/crm/receivable';
import {
  deleteSpu,
  getSpuPage,
  SaleStatus,
  updateSpuStatus,
} from '#/api/product/spu';
import { $t } from '#/locales';

import { editorQueries, useProductOperation } from '../operation';
import { statusLabel, useGridColumns, useGridFormSchema } from './data';
import Form from './modules/form.vue';

defineOptions({ name: 'ProductSpu' });
const { can, config, read, save, problem, blocked, busy } =
  useProductOperation();
const query = 'product:spu:query';
const [Editor, editor] = useVbenModal({
  connectedComponent: Form,
  destroyOnClose: true,
});
function refresh() {
  if (can(query)) void grid.query();
}
async function toggle({ id, version, status }: SpuRow) {
  await save(
    [query, 'product:spu:update-status'],
    (options) =>
      updateSpuStatus(
        {
          id,
          version,
          status: status === SaleStatus.ON ? SaleStatus.OFF : SaleStatus.ON,
        },
        options,
      ),
    refresh,
  );
}
async function remove({ id, version, status }: SpuRow) {
  if (status !== SaleStatus.OFF) return;
  await save(
    [query, 'product:spu:delete'],
    (options) => deleteSpu({ id, version }, options),
    refresh,
  );
}
const [Grid, grid] = useVbenVxeGrid<SpuRow>({
  formOptions: {
    schema: useGridFormSchema(can),
    commonConfig: { labelWidth: 105 },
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
          const result = await read(() =>
            getSpuPage(
              { ...filters, page: page.currentPage, pageSize: page.pageSize },
              config(),
            ),
          );
          blocked.value = false;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<SpuRow>,
});
</script>
<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!can(query)"
      type="warning"
      :title="$t('product.denied')"
      :closable="false"
    />
    <template v-else>
      <ElAlert
        v-if="problem"
        class="mb-4!"
        type="warning"
        :closable="false"
        :title="problem"
      />
      <Editor @refresh="refresh" />
      <Grid :table-title="$t('product.spu')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                auth: ['product:spu:create'],
                ifShow: can(...editorQueries),
                label: $t('product.create'),
                onClick: () => editor.setData({ kind: 'create' }).open(),
              },
            ]"
          />
        </template>
        <template #cover="{ row }">
          <ElImage
            v-if="row.coverUrl"
            class="size-10 rounded"
            :src="row.coverUrl"
            fit="cover"
            :preview-src-list="[row.coverUrl]"
            preview-teleported
          /><span v-else>—</span>
        </template>
        <template #priceRange="{ row }">
          {{ formatFen(row.minPriceFen) }} – {{ formatFen(row.maxPriceFen) }}
        </template>
        <template #stock="{ row }">
          {{ row.availableStock }}
          <ElTag v-if="row.availableStock === 0" type="warning" size="small">
            {{ $t('product.soldOut') }}
          </ElTag>
        </template>
        <template #status="{ row }">
          <ElTag :type="row.status === SaleStatus.ON ? 'success' : 'info'">
            {{ statusLabel(row.status) }}
          </ElTag>
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: [query],
                label: $t('product.detail'),
                onClick: () =>
                  editor.setData({ kind: 'detail', id: row.id }).open(),
              },
              {
                type: 'text',
                auth: ['product:spu:update'],
                ifShow: can(...editorQueries),
                label: $t('product.edit'),
                onClick: () =>
                  editor.setData({ kind: 'edit', id: row.id }).open(),
              },
              {
                type: 'text',
                auth: ['product:spu:update-status'],
                label: $t(
                  row.status === SaleStatus.ON
                    ? 'product.unpublish'
                    : 'product.publish',
                ),
                disabled: blocked || busy,
                popConfirm: {
                  title: $t(
                    row.status === SaleStatus.ON
                      ? 'product.confirmOff'
                      : 'product.confirmOn',
                    [row.name],
                  ),
                  confirm: () => toggle(row),
                },
              },
              {
                type: 'text',
                auth: ['product:spu:delete'],
                ifShow: row.status === SaleStatus.OFF,
                label: $t('product.delete'),
                danger: true,
                disabled: blocked || busy || row.reservedStock > 0,
                popConfirm: {
                  title: $t('product.confirmDelete', [row.name]),
                  confirm: () => remove(row),
                },
              },
            ]"
          />
        </template>
      </Grid>
    </template>
  </Page>
</template>
