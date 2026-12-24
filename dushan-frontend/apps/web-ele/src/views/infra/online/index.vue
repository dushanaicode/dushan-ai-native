<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraOnlineApi } from '#/api/infra/online';

import { computed } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { forceLogout, getOnlineList } from '#/api/infra/online';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  ONLINE_FORCE_LOGOUT_PERMISSION,
  useGridColumns,
  useGridFormSchema,
} from './data';

defineOptions({ name: 'InfraOnline' });

const operation = useSessionOperation();

const { hasAccessByCodes } = useAccess();
const canForceLogout = computed(() =>
  hasAccessByCodes([ONLINE_FORCE_LOGOUT_PERMISSION]),
);

function handleRefresh() {
  gridApi.query();
}

function normalizeOptionalQuery(value: unknown): string | undefined {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

function normalizeSearchParams(
  formValues: Record<string, unknown>,
  page: { currentPage: number; pageSize: number },
): InfraOnlineApi.OnlineInfoReqVO {
  return {
    ipaddr: normalizeOptionalQuery(formValues.ipaddr),
    page: page.currentPage,
    pageSize: page.pageSize,
    userName: normalizeOptionalQuery(formValues.userName),
  };
}

function getOnlineDisplayName(row: InfraOnlineApi.OnlineInfoRespVO) {
  return row.userName || row.tokenId || $t('page.infra.online.title');
}

function resolveForceLogoutTokenId(
  row: InfraOnlineApi.OnlineInfoRespVO,
): null | string {
  if (!canForceLogout.value) {
    ElMessage.warning($t('page.infra.online.noPermission'));
    return null;
  }

  if (typeof row.tokenId !== 'string' || row.tokenId.trim().length === 0) {
    ElMessage.warning($t('page.infra.online.missingSessionId'));
    return null;
  }

  return row.tokenId;
}

/** 强退用户 */
async function handleForceLogout(row: InfraOnlineApi.OnlineInfoRespVO) {
  if (!operation.isCurrent()) return;
  const tokenId = resolveForceLogoutTokenId(row);
  if (tokenId === null) {
    return;
  }

  const displayName = getOnlineDisplayName(row);
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('page.infra.online.signingOut', [displayName]),
  });

  try {
    const success = await forceLogout(tokenId, operation.config);
    if (!operation.isCurrent()) return;
    if (!success) {
      ElMessage.error($t('page.infra.online.signOutFailed', [displayName]));
      return;
    }
    ElMessage.success($t('page.infra.online.signedOut', [displayName]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

const [Grid, gridApi] = useVbenVxeGrid({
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
          return await getOnlineList(normalizeSearchParams(formValues, page));
        },
      },
    },
    rowConfig: {
      keyField: 'tokenId',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<InfraOnlineApi.OnlineInfoRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <Grid :table-title="$t('page.infra.online.title')">
      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('page.infra.online.forceSignOut'),
              type: 'text',
              danger: true,
              icon: 'lucide:log-out',
              auth: [ONLINE_FORCE_LOGOUT_PERMISSION],
              disabled: !row.tokenId,
              popConfirm: {
                title: $t('page.infra.online.confirmSignOut', [
                  getOnlineDisplayName(row),
                ]),
                confirm: handleForceLogout.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
