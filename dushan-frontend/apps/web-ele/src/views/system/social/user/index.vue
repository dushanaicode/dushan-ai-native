<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSocialUserApi } from '#/api/system/social/user';

import { onMounted, ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElTag } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getSocialProviderTypes } from '#/api/system/social/client';
import { getSocialUserPage } from '#/api/system/social/user';

import { useGridColumns, useGridFormSchema } from './data';
import SocialUserDetail from './modules/detail.vue';

defineOptions({ name: 'SystemSocialUser' });

const providerNameMap = ref<Record<number, string>>({});

function formatSocialProviderName(type?: number) {
  if (type === undefined || type === null) return '-';
  return providerNameMap.value[type] ?? String(type);
}

onMounted(async () => {
  const providers = await getSocialProviderTypes();
  providerNameMap.value = Object.fromEntries(
    providers.map((item) => [item.type, item.name]),
  );
});

const [SocialUserDetailModal, socialUserDetailModalApi] = useVbenModal({
  connectedComponent: SocialUserDetail,
  destroyOnClose: true,
});

function onDetail(row: SystemSocialUserApi.SocialUserRespVO) {
  socialUserDetailModalApi.setData(row).open();
}

const [Grid] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getSocialUserPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          });
        },
      },
    },
    rowConfig: {
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<SystemSocialUserApi.SocialUserRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <SocialUserDetailModal />

    <Grid :table-title="$t('page.system.socialUser.title')">
      <template #type="{ row }">
        <ElTag>{{ formatSocialProviderName(row.type) }}</ElTag>
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.view', ['']),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['system:social:user:query'],
              onClick: onDetail.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
