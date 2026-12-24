<script setup lang="ts">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Property } from '#/api/product/property';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElTag, ElTooltip } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { deleteProperty, getPropertyPage } from '#/api/product/property';
import { $t } from '#/locales';

import BaseForm from '../modules/base-form.vue';
import { useProductOperation } from '../operation';
import { useGridColumns, useGridFormSchema } from './data';

defineOptions({ name: 'ProductProperty' });
const { can, config, read, save, problem, blocked, busy } =
  useProductOperation();
const query = 'product:property:query';
const [Editor, editor] = useVbenModal({
  connectedComponent: BaseForm,
  destroyOnClose: true,
});
function refresh() {
  if (can(query)) void grid.query();
}
function edit(row?: Property) {
  if (!can(query, row ? 'product:property:update' : 'product:property:create'))
    return;

  editor.setData({ kind: 'property', row }).open();
}
async function remove({ id, version }: Property) {
  await save(
    [query, 'product:property:delete'],
    (options) => deleteProperty({ id, version }, options),
    refresh,
  );
}
const [Grid, grid] = useVbenVxeGrid<Property>({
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
            getPropertyPage(
              { ...filters, page: page.currentPage, pageSize: page.pageSize },
              config(),
            ),
          );
          blocked.value = false;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<Property>,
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
      <Grid :table-title="$t('product.property')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                auth: ['product:property:create'],
                label: $t('product.create'),
                onClick: () => edit(),
              },
            ]"
          />
        </template>
        <template #values="{ row }">
          <div class="flex items-center gap-1 overflow-hidden">
            <ElTag
              v-for="item in row.values.slice(0, 3)"
              :key="item.id"
              class="min-w-0"
            >
              <span class="block max-w-24 truncate" :title="item.name">{{
                item.name
              }}</span>
            </ElTag>
            <ElTooltip
              v-if="row.values.length > 3"
              :content="
                row.values
                  .map((item: Property['values'][number]) => item.name)
                  .join(' · ')
              "
              :popper-style="{
                maxWidth: 'min(400px,80vw)',
                overflowWrap: 'anywhere',
              }"
            >
              <ElTag>+{{ row.values.length - 3 }}</ElTag>
            </ElTooltip>
          </div>
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: ['product:property:update'],
                label: $t('product.edit'),
                onClick: () => edit(row),
              },
              {
                type: 'text',
                auth: ['product:property:delete'],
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
