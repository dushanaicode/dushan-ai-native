<script lang="ts" setup>
import type { SystemNoticeLogApi } from '#/api/system/notification/notice-log';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElDescriptions,
  ElDescriptionsItem,
  ElMessage,
  ElTable,
  ElTableColumn,
  ElTag,
} from 'element-plus';

import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getNoticeLogDetail } from '#/api/system/notification/notice-log';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';

defineOptions({ name: 'SystemNoticeLogDetail' });

const detail = ref<SystemNoticeLogApi.NoticeLogDetailRespVO>();
const loadError = ref('');

const publisherInfo = computed(() => detail.value?.publisherInfo || {});
const messages = computed(() => detail.value?.messages || []);
const targetDeptNames = computed(() => detail.value?.targetDeptNames || []);
const targetUserIds = computed(() => detail.value?.targetUserIds || []);

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      detail.value = undefined;
      loadError.value = '';
      return;
    }

    loadError.value = '';
    const data = modalApi.getData() as
      | SystemNoticeLogApi.NoticeLogRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.noticeLog.missingId'));
      await modalApi.close();
      return;
    }

    modalApi.lock();
    try {
      detail.value = await getNoticeLogDetail(data.id);
    } catch (error) {
      detail.value = undefined;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.noticeLog.loadFailed');
      const resolved = getErrorMessage(error, fallback).trim();
      loadError.value = resolved.length > 0 ? resolved : fallback;
      notifyError(error, loadError.value);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    class="w-[860px]"
    :title="$t('page.system.noticeLog.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-2 mb-3"
      show-icon
      type="error"
    />
    <div v-if="detail" class="flex flex-col gap-4 p-2">
      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.noticeLog.info')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.logId')">
          {{ detail.id }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.id')">
          {{ detail.noticeId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.name')" :span="2">
          {{ detail.noticeTitle }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.type')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_NOTICE_TYPE"
            :value="detail.noticeType"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.target')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_PUSH_TARGET_TYPE"
            :value="detail.pushTargetType"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.notice.channels')"
          :span="2"
        >
          <div class="flex flex-wrap gap-1">
            <DictTag
              v-for="channel in detail.pushChannels"
              :key="channel"
              :type="DICT_TYPE.SYSTEM_NOTIFICATION_CHANNEL"
              :value="channel"
            />
          </div>
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.status')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_NOTICE_PUSH_STATUS"
            :value="detail.pushStatus"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.createTime')">
          {{ detail.createTime ? formatDateTime(detail.createTime) : '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="4"
        border
        size="small"
        :title="$t('page.system.noticeLog.result')"
      >
        <ElDescriptionsItem :label="$t('page.system.noticeLog.total')">
          {{ detail.totalCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.accepted')">
          {{ detail.successCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.finalDeliveredCount')"
        >
          {{ detail.finalDeliveredCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.unknown')">
          {{ detail.unknownCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.failed')">
          {{ detail.failCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.partialFailCount')"
        >
          {{ detail.partialFailCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.noticeLog.skipped')">
          {{ detail.skippedCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.partialSkippedCount')"
        >
          {{ detail.partialSkippedCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.notice.departments')"
          :span="4"
        >
          <div class="flex flex-wrap gap-1">
            <ElTag
              v-for="deptName in targetDeptNames"
              :key="deptName"
              size="small"
              type="info"
            >
              {{ deptName }}
            </ElTag>
            <span v-if="targetDeptNames.length === 0">-</span>
          </div>
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.users')" :span="4">
          <div class="flex flex-wrap gap-1">
            <ElTag
              v-for="userId in targetUserIds"
              :key="userId"
              size="small"
              type="info"
            >
              #{{ userId }}
            </ElTag>
            <span v-if="targetUserIds.length === 0">-</span>
          </div>
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.common.publisher')"
      >
        <ElDescriptionsItem :label="$t('registration.nickname')">
          {{ publisherInfo.nickname || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('authentication.username')">
          {{ publisherInfo.username || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.browser')">
          {{ publisherInfo.browser || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.os')">
          {{ publisherInfo.os || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem label="IP">
          {{ publisherInfo.ipaddr || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.deptId')">
          {{ publisherInfo.deptId ?? '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElTable :data="messages" border size="small">
        <ElTableColumn
          :label="$t('page.system.common.messageId')"
          prop="id"
          width="110"
        />
        <ElTableColumn
          :label="$t('page.system.common.userId')"
          prop="userId"
          width="110"
        />
        <ElTableColumn :label="$t('authentication.username')" min-width="130">
          <template #default="{ row }">
            {{ row.username || '-' }}
          </template>
        </ElTableColumn>
        <ElTableColumn
          :label="$t('registration.nickname')"
          prop="nickname"
          min-width="130"
        />
        <ElTableColumn :label="$t('page.system.common.userType')" width="110">
          <template #default="{ row }">
            <DictTag :type="DICT_TYPE.USER_TYPE" :value="row.userType" />
          </template>
        </ElTableColumn>
        <ElTableColumn
          :label="$t('page.system.message.readStatus')"
          width="110"
        >
          <template #default="{ row }">
            <DictTag
              :type="DICT_TYPE.INFRA_BOOLEAN_STRING"
              :value="row.readStatus"
            />
          </template>
        </ElTableColumn>
        <ElTableColumn
          :label="$t('page.system.message.readTime')"
          min-width="170"
        >
          <template #default="{ row }">
            {{ row.readTime ? formatDateTime(row.readTime) : '-' }}
          </template>
        </ElTableColumn>
        <ElTableColumn
          :label="$t('page.system.common.createTime')"
          min-width="170"
        >
          <template #default="{ row }">
            {{ row.createTime ? formatDateTime(row.createTime) : '-' }}
          </template>
        </ElTableColumn>
      </ElTable>
    </div>
  </Modal>
</template>
