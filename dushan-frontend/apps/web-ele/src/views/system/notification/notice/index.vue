<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemNoticeApi } from '#/api/system/notification/notice';

import { ref } from 'vue';
import { useRouter } from 'vue-router';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteNotice,
  deleteNoticeList,
  getNoticePage,
  updateNoticeStatus,
} from '#/api/system/notification/notice';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import {
  isNoticePushSupportedUserType,
  useGridColumns,
  useGridFormSchema,
} from './data';
import NoticeForm from './modules/form.vue';
import PushTarget from './modules/push-target.vue';

defineOptions({ name: 'SystemNotice' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const router = useRouter();
const checkedIds = ref<string[]>([]);

const [NoticeFormModal, noticeFormModalApi] = useVbenModal({
  connectedComponent: NoticeForm,
  destroyOnClose: true,
});

const [PushTargetModal, pushTargetModalApi] = useVbenModal({
  connectedComponent: PushTarget,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  noticeFormModalApi.setData(null).open();
}

function onEdit(row: SystemNoticeApi.NoticeRespVO) {
  noticeFormModalApi.setData(row).open();
}

function onPush(row: SystemNoticeApi.NoticeRespVO) {
  pushTargetModalApi.setData(row).open();
}

function onViewLog(row?: SystemNoticeApi.NoticeRespVO) {
  router.push({
    path: '/system/notification/notice-log',
    query: row?.id ? { noticeId: row.id } : undefined,
  });
}

async function onDelete(row: SystemNoticeApi.NoticeRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.title]),
  });

  try {
    await deleteNotice(row.id, operation.config);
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
    await deleteNoticeList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: SystemNoticeApi.NoticeRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [row.title, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateNoticeStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemNoticeApi.NoticeRespVO[];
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
    columns: useGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getNoticePage({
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
  } as VxeTableGridOptions<SystemNoticeApi.NoticeRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <NoticeFormModal @success="handleRefresh" />
    <PushTargetModal @success="handleRefresh" />

    <Grid :table-title="$t('page.system.notice.title')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.notice.entity'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:notification:create'],
              onClick: onCreate,
            },
            {
              label: $t('page.system.noticeLog.title'),
              type: 'primary',
              icon: 'lucide:list-checks',
              auth: ['system:notification:log:query'],
              onClick: () => onViewLog(),
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:notification:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.notice.batchCount', [checkedIds.length]),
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
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['system:notification:update'],
              disabled: row.builtin === 1,
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['system:notification:delete'],
              disabled: row.builtin === 1,
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.title]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.system.notice.send'),
              icon: 'lucide:send',
              auth: ['system:notification:send'],
              ifShow: isNoticePushSupportedUserType(row.userType),
              onClick: onPush.bind(null, row),
            },
            {
              label: $t('page.system.noticeLog.title'),
              icon: 'lucide:list-checks',
              auth: ['system:notification:log:query'],
              onClick: onViewLog.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
