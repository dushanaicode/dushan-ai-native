<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiModelApi } from '#/api/ai/model';
import type { AiProviderApi } from '#/api/ai/provider';
import type { SwitchStatusValue } from '#/constants/status';

import { computed, onScopeDispose, shallowRef } from 'vue';

import { useAccess } from '@vben/access';
import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getModelPage, setModelStatus } from '#/api/ai/model';
import { getProviderPage, setProviderStatus } from '#/api/ai/provider';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  reportConflict,
  useGridFormSchema,
  useModelGridColumns,
  useProviderGridColumns,
} from './data';
import ModelForm from './modules/model-form.vue';
import ProviderForm from './modules/provider-form.vue';
import RotateKeyForm from './modules/rotate-key-form.vue';

defineOptions({ name: 'AiCatalog' });
const { hasAccessByCodes, hasAccessByRoles } = useAccess();
const allowed = computed(
  () =>
    hasAccessByRoles(['super_admin']) &&
    hasAccessByCodes(['ai:provider:query']) &&
    hasAccessByCodes(['ai:model:query']),
);
const operation = useSessionOperation();
const selected = shallowRef<AiProviderApi.Provider>();
const [Provider, provider] = useVbenModal({
  connectedComponent: ProviderForm,
  destroyOnClose: true,
});
const [Model, model] = useVbenModal({
  connectedComponent: ModelForm,
  destroyOnClose: true,
});
const [Rotate, rotate] = useVbenModal({
  connectedComponent: RotateKeyForm,
  destroyOnClose: true,
});
const controller = new AbortController();
const config = { ...operation.config, signal: controller.signal };
let models = new AbortController();
onScopeDispose(() => {
  controller.abort();
  models.abort();
});
function select(row: AiProviderApi.Provider | undefined) {
  models.abort();
  models = new AbortController();
  const refresh = !!selected.value;
  selected.value = row;
  if (row && refresh) void modelGrid.reload();
}
async function statusChange(
  kind: 'model' | 'provider',
  status: SwitchStatusValue,
  row: AiModelApi.Model | AiProviderApi.Provider,
) {
  if (
    status === SwitchStatus.DISABLED &&
    !(await confirm({ content: $t('ai.disableHint', [row.name]) }).then(
      () => true,
      () => false,
    ))
  )
    return false;
  if (
    !operation.isCurrent() ||
    !allowed.value ||
    !hasAccessByCodes(['ai:' + kind + ':update'])
  )
    return false;
  const { id, version } = row;
  try {
    await (kind === 'model' ? setModelStatus : setProviderStatus)(
      { id, version, status },
      config,
    );
    if (!operation.isCurrent()) return false;
    row.version++;
    return true;
  } catch (error) {
    reportConflict(error);
    return false;
  }
}
const [Providers, providerGrid] = useVbenVxeGrid<AiProviderApi.Provider>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 74 },
    wrapperClass: 'grid-cols-1 lg:grid-cols-[1fr_1fr_auto]',
    showCollapseButton: false,
  },
  gridOptions: {
    columns: useProviderGridColumns((status, row) =>
      statusChange('provider', status, row),
    ),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      ajax: {
        query: async ({ page }, filters) => {
          const result = await getProviderPage(
            {
              page: page.currentPage,
              pageSize: page.pageSize,
              name:
                filters.name?.trim() === '' ? undefined : filters.name?.trim(),
              status: filters.status,
            },
            config,
          );
          if (operation.isCurrent())
            select(
              result.items.find((r) => r.id === selected.value?.id) ??
                result.items[0],
            );
          return result;
        },
      },
    },
  } as VxeTableGridOptions<AiProviderApi.Provider>,
});
const [Models, modelGrid] = useVbenVxeGrid<AiModelApi.Model>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 74 },
    wrapperClass: 'grid-cols-1 lg:grid-cols-[1fr_1fr_auto]',
    showCollapseButton: false,
  },
  gridOptions: {
    columns: useModelGridColumns((status, row) =>
      statusChange('model', status, row),
    ),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      ajax: {
        query: ({ page }, filters) =>
          getModelPage(
            {
              providerId: selected.value!.id,
              page: page.currentPage,
              pageSize: page.pageSize,
              name:
                filters.name?.trim() === '' ? undefined : filters.name?.trim(),
              status: filters.status,
            },
            { ...operation.config, signal: models.signal },
          ),
      },
    },
  } as VxeTableGridOptions<AiModelApi.Model>,
});
</script>

<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!allowed"
      type="warning"
      :closable="false"
      :title="$t('ai.denied')"
    />
    <div
      v-else
      class="grid h-full min-w-0 grid-cols-1 grid-rows-[minmax(370px,1fr)_minmax(370px,1fr)] gap-3 overflow-y-auto"
    >
      <Provider @saved="providerGrid.query()" />
      <Rotate @saved="providerGrid.query()" />
      <Model @saved="modelGrid.query()" />
      <Providers :table-title="$t('ai.provider')">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                label: $t('ai.addProvider'),
                auth: ['ai:provider:create'],
                onClick: () => provider.setData({ row: null }).open(),
              },
            ]"
          />
        </template>
        <template #provider="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: ['ai:provider:query'],
                label: row.name,
                onClick: () => select(row),
              },
            ]"
            :class="{ '[&_.el-button]:underline': selected?.id === row.id }"
          />
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('ai.edit'),
                auth: ['ai:provider:update'],
                onClick: () => provider.setData({ row }).open(),
              },
              {
                type: 'text',
                label: $t('ai.rotate'),
                auth: ['ai:provider:rotate'],
                ifShow: hasAccessByCodes(['ai:provider:update']),
                onClick: () => rotate.setData(row).open(),
              },
            ]"
          />
        </template>
      </Providers>
      <Models v-if="selected" :table-title="$t('ai.modelsOf', [selected.name])">
        <template #toolbar-tools>
          <TableAction
            :actions="[
              {
                type: 'primary',
                label: $t('ai.addModel'),
                auth: ['ai:model:create'],
                onClick: () =>
                  model.setData({ providerId: selected!.id, row: null }).open(),
              },
            ]"
          />
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('ai.edit'),
                auth: ['ai:model:update'],
                onClick: () =>
                  model.setData({ providerId: row.providerId, row }).open(),
              },
            ]"
          />
        </template>
      </Models>
    </div>
  </Page>
</template>
