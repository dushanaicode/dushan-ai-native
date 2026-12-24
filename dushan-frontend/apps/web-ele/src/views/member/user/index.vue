<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberUserApi } from '#/api/member/user';
import type { SwitchStatusValue } from '#/constants/status';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElAvatar, ElMessage, ElTag, ElTooltip } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMemberUserPage, updateMemberUserStatus } from '#/api/member/user';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import BatchTagForm from './modules/batch-tag-form.vue';
import MemberUserDetail from './modules/detail.vue';
import MemberUserForm from './modules/form.vue';
import MemberUserLevelForm from './modules/level-form.vue';
import MemberUserPointForm from './modules/point-form.vue';

defineOptions({ name: 'MemberUser' });

const operation = useSessionOperation();

const VISIBLE_TAG_COUNT = 2;

const dictionary = useDictionary();
const checkedIds = ref<string[]>([]);

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberUserForm,
  destroyOnClose: true,
});
const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: MemberUserDetail,
  destroyOnClose: true,
});
const [BatchTagModal, batchTagModalApi] = useVbenModal({
  connectedComponent: BatchTagForm,
  destroyOnClose: true,
});
const [LevelModal, levelModalApi] = useVbenModal({
  connectedComponent: MemberUserLevelForm,
  destroyOnClose: true,
});
const [PointModal, pointModalApi] = useVbenModal({
  connectedComponent: MemberUserPointForm,
  destroyOnClose: true,
});

function handleRefresh() {
  checkedIds.value = [];
  gridApi.grid.clearCheckboxRow();
  gridApi.query();
}

function onDetail(row: MemberUserApi.UserRespVO) {
  detailModalApi.setData(row).open();
}

function onEdit(row: MemberUserApi.UserRespVO) {
  formModalApi.setData(row).open();
}

function onUpdateLevel(row: MemberUserApi.UserRespVO) {
  levelModalApi.setData(row).open();
}

function onUpdatePoint(row: MemberUserApi.UserRespVO) {
  pointModalApi.setData(row).open();
}

function onBatchTag() {
  batchTagModalApi.setData({ userIds: [...checkedIds.value] }).open();
}

function onSelectionChange({
  records,
}: {
  records: MemberUserApi.UserRespVO[];
}) {
  checkedIds.value = records.map((item) => item.id);
}

async function onStatusChange(
  status: SwitchStatusValue,
  row: MemberUserApi.UserRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(DICT_TYPE.COMMON_STATUS, status);
  const displayName = row.nickname ?? row.mobile ?? targetId;
  const confirmed = await confirm({
    content: $t('page.member.user.confirmStatus', [displayName, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateMemberUserStatus({ id: targetId, status }, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

const [Grid, gridApi] = useVbenVxeGrid<MemberUserApi.UserRespVO>({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: onSelectionChange,
    checkboxChange: onSelectionChange,
  },
  gridOptions: {
    columns: useGridColumns(onStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: (
          { page }: { page: { currentPage: number; pageSize: number } },
          formValues: MemberUserApi.UserPageReqVO,
        ) =>
          getMemberUserPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberUserApi.UserRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />
    <DetailModal />
    <BatchTagModal @success="handleRefresh" />
    <LevelModal @success="handleRefresh" />
    <PointModal @success="handleRefresh" />

    <Grid :table-title="$t('page.member.user.listTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('page.member.user.batchTag'),
              type: 'primary',
              icon: 'lucide:tags',
              disabled: checkedIds.length === 0,
              auth: ['member:tag:update'],
              onClick: onBatchTag,
            },
          ]"
        />
      </template>

      <template #user="{ row }">
        <div class="flex items-center gap-2">
          <ElAvatar :size="28" :src="row.avatar ?? undefined" class="shrink-0">
            {{
              (
                row.nickname ??
                row.username ??
                $t('page.member.user.avatarInitial')
              ).slice(0, 1)
            }}
          </ElAvatar>
          <span class="truncate">
            {{ row.nickname ?? row.username ?? '-' }}
          </span>
        </div>
      </template>

      <template #tags="{ row }">
        <ElTooltip
          v-if="row.tagNames.length > 0"
          :content="row.tagNames.join($t('page.member.user.tagSeparator'))"
          placement="top"
        >
          <div
            class="flex w-full flex-nowrap items-center justify-center gap-1 overflow-hidden"
          >
            <ElTag
              v-for="tagName in row.tagNames.slice(0, VISIBLE_TAG_COUNT)"
              :key="tagName"
              class="max-w-full min-w-0 overflow-hidden [&_.el-tag\_\_content]:min-w-0 [&_.el-tag\_\_content]:truncate"
              size="small"
              type="info"
            >
              {{ tagName }}
            </ElTag>
            <ElTag
              v-if="row.tagNames.length > VISIBLE_TAG_COUNT"
              class="shrink-0"
              size="small"
              type="info"
            >
              +{{ row.tagNames.length - VISIBLE_TAG_COUNT }}
            </ElTag>
          </div>
        </ElTooltip>
        <span v-else>-</span>
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:user:query'],
              onClick: onDetail.bind(null, row),
            },
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['member:user:update'],
              onClick: onEdit.bind(null, row),
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.member.user.adjustLevel'),
              icon: 'lucide:award',
              auth: ['member:user:update-level'],
              onClick: onUpdateLevel.bind(null, row),
            },
            {
              label: $t('page.member.user.adjustPoints'),
              icon: 'lucide:coins',
              auth: ['member:user:update-point'],
              onClick: onUpdatePoint.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
