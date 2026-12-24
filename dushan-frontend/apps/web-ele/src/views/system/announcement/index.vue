<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemAnnouncementApi } from '#/api/system/announcement';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  ANNOUNCEMENT_STATUS_DRAFT,
  ANNOUNCEMENT_STATUS_WAIT_PUBLISH,
  deleteAnnouncement,
  deleteAnnouncementList,
  getAnnouncementPage,
  notifySystemError,
  publishAnnouncement,
  scheduleAnnouncement,
} from '#/api/system/announcement';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  parseAnnouncementTime,
  useGridColumns,
  useGridFormSchema,
} from './data';
import AnnouncementForm from './modules/form.vue';
import AnnouncementPreview from './modules/preview.vue';

defineOptions({ name: 'SystemAnnouncement' });

const operation = useSessionOperation();

const checkedIds = ref<string[]>([]);

const [AnnouncementFormModal, announcementFormModalApi] = useVbenModal({
  connectedComponent: AnnouncementForm,
  destroyOnClose: true,
});

const [PreviewModal, previewModalApi] = useVbenModal({
  connectedComponent: AnnouncementPreview,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  announcementFormModalApi.setData(null).open();
}

function onEdit(row: SystemAnnouncementApi.AnnouncementRespVO) {
  announcementFormModalApi.setData(row).open();
}

function onPreview(row: SystemAnnouncementApi.AnnouncementRespVO) {
  previewModalApi.setData(row).open();
}

async function onDelete(row: SystemAnnouncementApi.AnnouncementRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.title]),
  });

  try {
    await deleteAnnouncement(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.title]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting'),
  });

  try {
    await deleteAnnouncementList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function runStatusAction(action: () => Promise<unknown>, text: string) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text,
  });

  try {
    await action();
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    handleRefresh();
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifySystemError(
      error,
      $t('page.system.announcement.actionFailed', [text]),
    );
  } finally {
    loadingInstance.close();
  }
}

async function onPublish(row: SystemAnnouncementApi.AnnouncementRespVO) {
  if (!operation.isCurrent()) return;
  const targetId = row.id;
  const confirmed = await confirm({
    content: $t('page.system.announcement.publishConfirm', [row.title]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  await runStatusAction(
    () => publishAnnouncement(targetId, operation.config),
    $t('page.system.announcement.publishing'),
  );
}

async function onSchedule(row: SystemAnnouncementApi.AnnouncementRespVO) {
  if (!operation.isCurrent()) return;
  const targetId = row.id;
  if (!row.publishTime) {
    ElMessage.warning($t('page.system.announcement.futureTime'));
    return;
  }
  const publishTs = parseAnnouncementTime(row.publishTime);
  const expireTs = parseAnnouncementTime(row.expireTime);
  if (publishTs !== null && expireTs !== null && expireTs <= publishTs) {
    ElMessage.warning($t('page.system.announcement.expiryAfterPublish'));
    return;
  }

  const confirmed = await confirm({
    content: $t('page.system.announcement.scheduleConfirm', [row.title]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  await runStatusAction(
    () => scheduleAnnouncement(targetId, operation.config),
    $t('page.system.announcement.scheduling'),
  );
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemAnnouncementApi.AnnouncementRespVO[];
}) {
  checkedIds.value = records.map((item) => item.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getAnnouncementPage({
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
  } as VxeTableGridOptions<SystemAnnouncementApi.AnnouncementRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <AnnouncementFormModal @success="handleRefresh" />
    <PreviewModal />

    <Grid :table-title="$t('page.system.announcement.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.announcement.entity'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:announcement:create'],
              onClick: onCreate,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:announcement:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.announcement.batchCount', [
                    checkedIds.length,
                  ]),
                ]),
                confirm: onDeleteBatch.bind(null, checkedIds),
              },
            },
          ]"
        />
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('utils.editor.preview'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['system:announcement:query'],
              onClick: onPreview.bind(null, row),
            },
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['system:announcement:update'],
              disabled:
                row.status !== ANNOUNCEMENT_STATUS_DRAFT &&
                row.status !== ANNOUNCEMENT_STATUS_WAIT_PUBLISH,
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['system:announcement:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.title]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.system.announcement.publish'),
              icon: 'lucide:send',
              auth: ['system:announcement:update'],
              disabled:
                row.status !== ANNOUNCEMENT_STATUS_DRAFT &&
                row.status !== ANNOUNCEMENT_STATUS_WAIT_PUBLISH,
              onClick: onPublish.bind(null, row),
            },
            {
              label: $t('page.system.announcement.schedule'),
              icon: 'lucide:clock-3',
              auth: ['system:announcement:update'],
              disabled: row.status !== ANNOUNCEMENT_STATUS_DRAFT,
              onClick: onSchedule.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
