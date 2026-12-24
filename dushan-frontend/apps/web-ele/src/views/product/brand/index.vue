<script setup lang="ts">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Brand } from '#/api/product/brand';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElImage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { deleteBrand, getBrandPage } from '#/api/product/brand';
import { $t } from '#/locales';

import BaseForm from '../modules/base-form.vue';
import { useProductOperation } from '../operation';
import { useGridColumns, useGridFormSchema } from './data';

defineOptions({ name: 'ProductBrand' });
const { can, config, read, save, problem, blocked, busy } =
  useProductOperation();
const query = 'product:brand:query';
const [Editor, editor] = useVbenModal({
  connectedComponent: BaseForm,
  destroyOnClose: true,
});
function refresh() {
  if (can(query)) void grid.query();
}
function edit(row?: Brand) {
  if (!can(query, row ? 'product:brand:update' : 'product:brand:create'))
    return;

  editor.setData({ kind: 'brand', row }).open();
}
async function remove({ id, version }: Brand) {
  await save(
    [query, 'product:brand:delete'],
    (options) => deleteBrand({ id, version }, options),
    refresh,
  );
}
const [Grid, grid] = useVbenVxeGrid<Brand>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 110 },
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
            getBrandPage(
              { ...filters, page: page.currentPage, pageSize: page.pageSize },
              config(),
            ),
          );
          blocked.value = false;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<Brand>,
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
      <Grid :table-title="$t('product.brand')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                auth: ['product:brand:create'],
                label: $t('product.create'),
                onClick: () => edit(),
              },
            ]"
          />
        </template>
        <template #image="{ row }">
          <ElImage
            v-if="row.logoUrl"
            class="size-10 rounded"
            :src="row.logoUrl"
            fit="cover"
            :preview-src-list="[row.logoUrl]"
            preview-teleported
          /><span v-else>—</span>
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: ['product:brand:update'],
                label: $t('product.edit'),
                onClick: () => edit(row),
              },
              {
                type: 'text',
                auth: ['product:brand:delete'],
                label: $t('product.delete'),
                disabled: blocked || busy,
                danger: true,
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
