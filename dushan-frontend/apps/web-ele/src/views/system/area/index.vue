<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemAreaApi } from '#/api/system/area';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElButton } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getAreaTree } from '#/api/system/area';

import { isIpNotInitializedError, useGridColumns } from './data';
import IpQueryForm from './modules/form.vue';

defineOptions({ name: 'SystemArea' });

const [IpQueryFormModal, ipQueryFormModalApi] = useVbenModal({
  connectedComponent: IpQueryForm,
  destroyOnClose: true,
});

const isExpanded = ref(false);
const ipServiceDisabled = ref(false);

function toggleExpand() {
  isExpanded.value = !isExpanded.value;
  gridApi.grid.setAllTreeExpand(isExpanded.value);
}

function handleQueryIp() {
  ipQueryFormModalApi.setData(null).open();
}

function handleRetry() {
  void gridApi.query();
}

const [Grid, gridApi] = useVbenVxeGrid({
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    pagerConfig: {
      enabled: false,
    },
    proxyConfig: {
      ajax: {
        query: async () => {
          try {
            const tree = await getAreaTree();
            ipServiceDisabled.value = false;
            return tree;
          } catch (error) {
            if (isIpNotInitializedError(error)) {
              ipServiceDisabled.value = true;
              return [];
            }
            ipServiceDisabled.value = false;
            throw error;
          }
        },
      },
    },
    rowConfig: {
      isHover: true,
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
    },
    treeConfig: {
      accordion: false,
      expandAll: false,
      reserve: true,
      rowField: 'id',
    },
  } as VxeTableGridOptions<SystemAreaApi.AreaNodeRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <IpQueryFormModal />

    <div
      v-if="ipServiceDisabled"
      class="flex h-full flex-col items-center justify-center gap-4 rounded-md bg-card p-6"
    >
      <ElAlert
        class="max-w-lg"
        :closable="false"
        :description="$t('page.system.area.disabledHint')"
        show-icon
        :title="$t('page.system.area.disabled')"
        type="warning"
      />
      <ElButton type="primary" @click="handleRetry">
        {{ $t('utils.userSelect.retry') }}
      </ElButton>
    </div>

    <Grid
      v-show="!ipServiceDisabled"
      :table-title="$t('page.system.area.title')"
    >
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('page.system.area.lookup'),
              type: 'primary',
              icon: ACTION_ICON.SEARCH,
              onClick: handleQueryIp,
            },
            {
              label: isExpanded
                ? $t('page.system.common.collapse')
                : $t('page.system.common.expand'),
              type: 'primary',
              icon: isExpanded
                ? 'lucide:fold-vertical'
                : 'lucide:unfold-vertical',
              onClick: toggleExpand,
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
