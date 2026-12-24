<script lang="ts" setup>
import type { MemberSegmentApi } from '#/api/member/segment';

import { onUnmounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { useVbenModal } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElButton,
  ElEmpty,
  ElMessage,
  ElPagination,
  ElTable,
  ElTableColumn,
} from 'element-plus';

import { notifyError } from '#/api/error-feedback';
import {
  getMemberSegmentUserIds,
  getMemberSegmentUserPage,
} from '#/api/member/segment';
import { $t } from '#/locales';

defineOptions({ name: 'MemberSegmentMembersModal' });

const { hasAccessByCodes } = useAccess();
const canViewUsers = hasAccessByCodes(['member:user:query']);

interface MemberIdRow {
  index: number;
  mobile: null | string;
  nickname: null | string;
  userId: string;
}

const PAGE_SIZE = 20;
const segment = ref<MemberSegmentApi.SegmentRespVO>();
const loadError = ref('');
const rows = ref<MemberIdRow[]>([]);
const total = ref(0);
const page = ref(1);
const loading = ref(false);
const loaded = ref(false);
let openGeneration = 0;
let requestSeq = 0;
let lastRequestedPage = 1;
let controller: AbortController | null = null;

function abortPending() {
  if (controller) {
    controller.abort();
    controller = null;
  }
}

async function loadPage(targetPage = 1) {
  const currentSegment = segment.value;
  if (!currentSegment) return;
  const segmentId = currentSegment.id;

  const generation = openGeneration;
  abortPending();
  const currentController = new AbortController();
  controller = currentController;
  const seq = ++requestSeq;
  lastRequestedPage = targetPage;
  loading.value = true;
  loadError.value = '';
  try {
    const params = { id: segmentId, page: targetPage, pageSize: PAGE_SIZE };
    const config = { signal: currentController.signal };
    const result = canViewUsers
      ? await getMemberSegmentUserPage(params, config)
      : await getMemberSegmentUserIds(params, config);
    if (
      currentController.signal.aborted ||
      generation !== openGeneration ||
      seq !== requestSeq
    ) {
      return;
    }
    const offset = (targetPage - 1) * PAGE_SIZE;
    rows.value = result.items.map((user, idx) => {
      const index = offset + idx + 1;
      if (typeof user === 'string') {
        return { index, mobile: null, nickname: null, userId: user };
      }
      return {
        index,
        mobile: user.mobile,
        nickname: user.nickname,
        userId: user.id,
      };
    });
    total.value = result.total;
    page.value = targetPage;
    loaded.value = true;
  } catch (error) {
    if (
      currentController.signal.aborted ||
      generation !== openGeneration ||
      seq !== requestSeq
    ) {
      return;
    }
    loadError.value = $t('page.member.segment.previewError');
    notifyError(error, loadError.value);
  } finally {
    if (controller === currentController) {
      controller = null;
    }
    if (generation === openGeneration && seq === requestSeq) {
      loading.value = false;
    }
  }
}

function retryLoad() {
  void loadPage(lastRequestedPage);
}

onUnmounted(() => {
  openGeneration += 1;
  requestSeq += 1;
  abortPending();
});

const [Modal, modalApi] = useVbenModal({
  onOpenChange(isOpen) {
    openGeneration += 1;
    requestSeq += 1;
    lastRequestedPage = 1;
    abortPending();
    segment.value = undefined;
    loadError.value = '';
    rows.value = [];
    total.value = 0;
    page.value = 1;
    loading.value = false;
    loaded.value = false;
    if (!isOpen) {
      return;
    }
    const data = modalApi.getData() as
      | MemberSegmentApi.SegmentRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.segment.previewMissingId');
      ElMessage.error(loadError.value);
      return;
    }
    segment.value = { ...data, id: data.id.trim() };
    void loadPage(1);
  },
});
</script>

<template>
  <Modal
    class="w-[min(720px,calc(100vw-2rem))]"
    :title="$t('page.member.segment.previewTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="loadError" class="mx-4 mb-4">
      <ElAlert :closable="false" show-icon type="error">
        <template #title>
          <div class="flex items-center justify-between gap-3">
            <span>{{ loadError }}</span>
            <ElButton
              v-if="segment"
              link
              size="small"
              type="primary"
              @click="retryLoad"
            >
              {{ $t('page.member.common.retry') }}
            </ElButton>
          </div>
        </template>
      </ElAlert>
    </div>
    <div v-if="segment" class="mx-4 flex flex-col gap-4">
      <div
        class="bg-muted/40 flex flex-wrap items-center justify-between gap-2 rounded-md px-3 py-2 text-sm"
      >
        <span>{{ $t('page.member.segment.previewName', [segment.name]) }}</span>
        <span>{{ $t('page.member.segment.matchedCount', [total]) }}</span>
        <span>
          {{
            $t('page.member.segment.calculatedAt', [
              segment.lastCalculateTime
                ? formatDateTime(segment.lastCalculateTime)
                : $t('page.member.segment.notCalculated'),
            ])
          }}
        </span>
      </div>

      <div v-loading="loading" class="min-h-40">
        <ElTable v-if="rows.length > 0" :data="rows" border size="small">
          <ElTableColumn
            :label="$t('page.member.segment.index')"
            prop="index"
            width="80"
            align="center"
          />
          <ElTableColumn
            :label="$t('page.member.user.id')"
            prop="userId"
            min-width="220"
          />
          <ElTableColumn
            v-if="canViewUsers"
            :label="$t('page.member.user.nickname')"
            prop="nickname"
            min-width="140"
            show-overflow-tooltip
          />
          <ElTableColumn
            v-if="canViewUsers"
            :label="$t('page.member.user.mobile')"
            prop="mobile"
            min-width="140"
          />
        </ElTable>
        <ElEmpty
          v-else-if="loaded"
          :description="
            total > 0
              ? $t('page.member.common.emptyPage')
              : $t('page.member.segment.noMembers')
          "
          :image-size="60"
        />
        <div
          v-if="total > PAGE_SIZE || (page > 1 && total > 0)"
          class="mt-3 flex justify-end"
        >
          <ElPagination
            :current-page="page"
            :page-size="PAGE_SIZE"
            :total="total"
            layout="total, prev, pager, next"
            size="small"
            @current-change="loadPage"
          />
        </div>
      </div>
    </div>
  </Modal>
</template>
