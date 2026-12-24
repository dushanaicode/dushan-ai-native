<script setup lang="ts">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Category } from '#/api/product/category';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElImage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { deleteCategory, getCategoryList } from '#/api/product/category';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';

import BaseForm from '../modules/base-form.vue';
import { useProductOperation } from '../operation';
import { useGridColumns } from './data';

defineOptions({ name: 'ProductCategory' });
const { can, config, read, save, problem, blocked, busy } =
  useProductOperation();
const query = 'product:category:query';
const [Editor, editor] = useVbenModal({
  connectedComponent: BaseForm,
  destroyOnClose: true,
});
function refresh() {
  if (can(query)) void grid.query();
}
function edit(row?: Category, parent?: Category) {
  if (!can(query, row ? 'product:category:update' : 'product:category:create'))
    return;
  let parentId = '0';
  if (row) parentId = row.parentId;
  if (parent) parentId = parent.id;
  const parentName =
    parentId === '0' ? '' : grid.grid.getRowById(parentId)!.name;
  editor.setData({ kind: 'category', row, parentId, parentName }).open();
}
async function remove({ id, version }: Category) {
  await save(
    [query, 'product:category:delete'],
    (options) => deleteCategory({ id, version }, options),
    refresh,
  );
}
const [Grid, grid] = useVbenVxeGrid<Category>({
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true },
    pagerConfig: { enabled: false },
    treeConfig: {
      transform: true,
      expandAll: true,
      parentField: 'parentId',
      rowField: 'id',
    },
    proxyConfig: {
      ajax: {
        query: async () => {
          const result = await read(() => getCategoryList(config()));
          blocked.value = false;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<Category>,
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
      <Grid :table-title="$t('product.category')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                auth: ['product:category:create'],
                label: $t('product.createRoot'),
                onClick: () => edit(),
              },
            ]"
          />
        </template>
        <template #image="{ row }">
          <ElImage
            v-if="row.imageUrl"
            class="size-10 rounded"
            :src="row.imageUrl"
            fit="cover"
            :preview-src-list="[row.imageUrl]"
            preview-teleported
          /><span v-else>—</span>
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: ['product:category:create'],
                label: $t('product.createChild'),
                ifShow:
                  row.parentId === '0' && row.status === SwitchStatus.ENABLED,
                onClick: () => edit(undefined, row),
              },
              {
                type: 'text',
                auth: ['product:category:update'],
                label: $t('product.edit'),
                onClick: () => edit(row),
              },
              {
                type: 'text',
                auth: ['product:category:delete'],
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
