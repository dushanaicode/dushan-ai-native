<script lang="ts" setup>
import type { SystemOperateLogApi } from '#/api/system/logger/operatelog';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import { ElDescriptions, ElDescriptionsItem, ElMessage } from 'element-plus';

defineOptions({ name: 'SystemOperateLogDetail' });

const formData = ref<SystemOperateLogApi.OperateLogRespVO>();

const userInfo = computed(() => formData.value?.userInfo || {});

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      formData.value = undefined;
      return;
    }

    const data = modalApi.getData() as
      | SystemOperateLogApi.OperateLogRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.operateLog.missingId'));
      await modalApi.close();
      return;
    }

    modalApi.lock();
    try {
      formData.value = data;
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    class="w-[700px]"
    :title="$t('page.system.operateLog.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="formData" class="flex flex-col gap-4 p-2">
      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.operateLog.info')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.logId')">
          {{ formData.id }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.trace')">
          {{ formData.traceId || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.module')">
          {{ formData.type || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.action')">
          {{ formData.subType || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.operateLog.content')"
          :span="2"
        >
          {{ formData.action || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          v-if="formData.extra"
          :label="$t('page.system.operateLog.extra')"
          :span="2"
        >
          {{ formData.extra }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.businessId')">
          {{ formData.bizId ?? '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.time')">
          {{ formData.createTime ? formatDateTime(formData.createTime) : '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.operateLog.userInfo')"
      >
        <ElDescriptionsItem :label="$t('registration.nickname')">
          {{ userInfo.nickname || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.member.user.username')">
          {{ userInfo.username || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.userId')">
          {{ formData.userId ?? '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.deptId')">
          {{ userInfo.dept_id ?? '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.operateLog.request')"
      >
        <ElDescriptionsItem :label="$t('page.system.operateLog.method')">
          {{ formData.requestMethod || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.url')">
          {{ formData.requestUrl || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.ip')">
          {{ formData.userIp || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.operateLog.location')">
          {{
            userInfo.location_status === 'disabled'
              ? $t('page.system.operateLog.ipDisabled')
              : userInfo.location || $t('page.system.operateLog.notRecorded')
          }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.browser')">
          {{ formData.browser || $t('page.system.operateLog.notRecorded') }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.os')">
          {{ formData.os || $t('page.system.operateLog.notRecorded') }}
        </ElDescriptionsItem>
        <ElDescriptionsItem label="UserAgent" :span="2">
          <span class="break-all text-xs text-muted-foreground">
            {{ formData.userAgent || '-' }}
          </span>
        </ElDescriptionsItem>
      </ElDescriptions>
    </div>
  </Modal>
</template>
