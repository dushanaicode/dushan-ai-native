<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemNoticeMessageApi } from '#/api/system/notification/notice-message';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { notifyError } from '#/api/error-feedback';
import {
  getMyNoticeMessagePage,
  updateAllNoticeMessageRead,
  updateNoticeMessageRead,
} from '#/api/system/notification/notice-message';
import { useRouteFilter } from '#/components/use-route-filter';
import { $t } from '#/locales';
import { useRealtime } from '#/services/realtime';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import NoticeMessageDetail from './modules/detail.vue';

defineOptions({ name: 'SystemNoticeMessage' });

const operation = useSessionOperation();

const checkedIds = ref<string[]>([]);
const notifications = useRealtime()?.notifications;

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: NoticeMessageDetail,
  destroyOnClose: true,
});

async function handleRefresh() {
  gridApi.query();
  try {
    await notifications?.refreshUnread();
  } catch (error) {
    notifyError(error, $t('utils.notification.failed'));
  }
}

function onDetail(row: SystemNoticeMessageApi.NoticeMessageRespVO) {
  detailModalApi.setData(row).open();
}

async function markRead(ids: string[]) {
  if (!operation.isCurrent()) return;
  if (isEmpty(ids)) {
    return;
  }

  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('page.system.message.marking'),
  });

  try {
    await updateNoticeMessageRead(ids, undefined, operation.config);
    if (!operation.isCurrent()) return;
    if (notifications) {
      notifications.syncRead(ids);
    }
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    await handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onRead(row: SystemNoticeMessageApi.NoticeMessageRespVO) {
  if (!row.readStatus) {
    await markRead([row.id]);
  }
  onDetail(row);
}

async function onReadBatch() {
  await markRead(checkedIds.value);
}

async function onReadAll() {
  if (!operation.isCurrent()) return;
  const confirmed = await confirm({
    content: $t('page.system.message.confirmAll'),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }

  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('page.system.message.markingAll'),
  });

  try {
    await updateAllNoticeMessageRead(undefined, operation.config);
    if (!operation.isCurrent()) return;
    if (notifications) {
      notifications.syncAllRead();
    }
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    await handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemNoticeMessageApi.NoticeMessageRespVO[];
}) {
  checkedIds.value = records
    .filter((item) => !item.readStatus)
    .map((item) => item.id);
}

const { autoLoad } = useRouteFilter(() => gridApi, 'readStatus', [true, false]);
const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    checkboxConfig: {
      checkMethod: ({ row }) => !row.readStatus,
    },
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      autoLoad,
      ajax: {
        query: async ({ page }, formValues) => {
          return await getMyNoticeMessagePage({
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
  } as VxeTableGridOptions<SystemNoticeMessageApi.NoticeMessageRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <DetailModal />

    <Grid :table-title="$t('utils.notification.myMessages')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('utils.notification.read'),
              type: 'primary',
              icon: 'lucide:mail-check',
              disabled: isEmpty(checkedIds),
              onClick: onReadBatch,
            },
            {
              label: $t('utils.notification.readAll'),
              type: 'primary',
              icon: 'lucide:mail-open',
              onClick: onReadAll,
            },
          ]"
        />
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: row.readStatus
                ? $t('common.detail')
                : $t('page.system.message.readAndView'),
              type: 'text',
              icon: row.readStatus ? ACTION_ICON.VIEW : 'lucide:mail-check',
              onClick: onRead.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
