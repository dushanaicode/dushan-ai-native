<script lang="ts" setup>
import type { Ref } from 'vue';

import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiChatApi } from '#/api/ai/chat';

import { inject, onScopeDispose } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { deleteConversation, getConversationPage } from '#/api/ai/chat';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

defineOptions({ name: 'AiChat' });
const panel = inject<
  Ref<
    | undefined
    | {
        forget: (id: string) => void;
        open: (row: AiChatApi.Conversation | null) => void;
      }
  >
>('aiChatPanel')!;
const { hasAccessByCodes } = useAccess();
const operation = useSessionOperation();
const controller = new AbortController();
onScopeDispose(() => controller.abort());
const config = { ...operation.config, signal: controller.signal };
const [Grid, grid] = useVbenVxeGrid<AiChatApi.Conversation>({
  gridOptions: {
    columns: [
      {
        field: 'title',
        title: $t('ai.conversation'),
        minWidth: 240,
        showOverflow: 'tooltip',
        formatter: ({ cellValue }) => cellValue ?? $t('ai.newChat'),
      },
      { field: 'modelName', title: $t('ai.model'), minWidth: 160 },
      {
        field: 'updateTime',
        title: $t('ai.updated'),
        formatter: 'formatDateTime',
        minWidth: 180,
      },
      {
        field: 'operation',
        title: $t('ai.actions'),
        minWidth: 176,
        fixed: 'right',
        slots: { default: 'actions' },
      },
    ],
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true },
    proxyConfig: {
      ajax: {
        query: ({ page }) =>
          getConversationPage(
            { page: page.currentPage, pageSize: page.pageSize },
            config,
          ),
      },
    },
  } as VxeTableGridOptions<AiChatApi.Conversation>,
});
async function remove(id: string) {
  if (!operation.isCurrent() || !hasAccessByCodes(['ai:chat:delete'])) return;
  const loading = ElLoading.service({ fullscreen: true });
  try {
    await deleteConversation(id, config);
    if (!operation.isCurrent()) return;
    panel.value?.forget(id);
    ElMessage.success($t('ai.deleted'));
    await grid.query();
  } finally {
    loading.close();
  }
}
</script>

<template>
  <Page auto-content-height>
    <Grid
      v-if="hasAccessByCodes(['ai:chat:query'])"
      :table-title="$t('ai.chat')"
    >
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              type: 'primary',
              auth: ['ai:chat:send'],
              label: $t('ai.newChat'),
              onClick: () => panel?.open(null),
            },
          ]"
        />
      </template>
      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              type: 'text',
              auth: ['ai:chat:query'],
              label: $t('ai.open'),
              onClick: () => panel?.open(row),
            },
            {
              type: 'text',
              danger: true,
              auth: ['ai:chat:delete'],
              label: $t('ai.delete'),
              popConfirm: {
                title: $t('ai.deleteHint'),
                confirm: () => remove(row.id),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
