<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemNoticeLogApi } from '#/api/system/notification/notice-log';

import { onActivated, onDeactivated, onMounted, watch } from 'vue';
import { useRoute } from 'vue-router';

import { Page, useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getNoticeLogPage } from '#/api/system/notification/notice-log';

import { useGridColumns, useGridFormSchema } from './data';
import NoticeLogDetail from './modules/detail.vue';

defineOptions({ name: 'SystemNoticeLog' });

const route = useRoute();
const pagePath = route.path;
const initialNoticeId = getRouteNoticeId();
let active = false;
let hydratedOnMount = false;
let syncedNoticeId: string | undefined = initialNoticeId;

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: NoticeLogDetail,
  destroyOnClose: true,
});

function getRouteNoticeId() {
  const rawValue = Array.isArray(route.query.noticeId)
    ? route.query.noticeId[0]
    : route.query.noticeId;
  return typeof rawValue === 'string' && /^\d+$/.test(rawValue)
    ? rawValue
    : undefined;
}

function onDetail(row: SystemNoticeLogApi.NoticeLogRespVO) {
  detailModalApi.setData(row).open();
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
      autoLoad: !initialNoticeId,
      ajax: {
        query: async ({ page }, formValues) => {
          return await getNoticeLogPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          });
        },
      },
    },
    rowConfig: {
      isHover: true,
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<SystemNoticeLogApi.NoticeLogRespVO>,
});

async function syncNoticeIdFromRoute(force = false) {
  const nextNoticeId = getRouteNoticeId();
  if (!force && nextNoticeId === syncedNoticeId) {
    return;
  }
  syncedNoticeId = nextNoticeId;
  await gridApi.formApi.setFieldValue('noticeId', nextNoticeId ?? '');
  await gridApi.formApi.submitForm();
}

onMounted(async () => {
  active = true;
  hydratedOnMount = true;
  if (initialNoticeId) {
    await syncNoticeIdFromRoute(true);
  }
});

onActivated(async () => {
  active = true;
  if (hydratedOnMount) {
    hydratedOnMount = false;
    return;
  }
  await syncNoticeIdFromRoute();
});

onDeactivated(() => {
  active = false;
});

watch(
  () => route.query.noticeId,
  () => {
    if (!active || route.path !== pagePath) {
      return;
    }
    void syncNoticeIdFromRoute();
  },
);
</script>

<template>
  <Page auto-content-height>
    <DetailModal />

    <Grid :table-title="$t('page.system.noticeLog.title')">
      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['system:notification:log:query'],
              onClick: onDetail.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
