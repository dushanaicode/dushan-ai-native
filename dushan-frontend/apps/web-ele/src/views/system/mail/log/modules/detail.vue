<script lang="ts" setup>
import type { SystemMailLogApi } from '#/api/system/mail/log';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { VbenTiptapPreview } from '@vben/plugins/tiptap';
import { formatDateTime } from '@vben/utils';

import { ElDescriptions, ElDescriptionsItem, ElMessage } from 'element-plus';

import { getMailLog } from '#/api/system/mail/log';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';

defineOptions({ name: 'SystemMailLogDetail' });

const detail = ref<SystemMailLogApi.MailLogRespVO>();

function formatJson(value?: Record<string, any>) {
  if (!value || Object.keys(value).length === 0) {
    return '-';
  }
  return JSON.stringify(value, null, 2);
}

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      detail.value = undefined;
      return;
    }

    const data = modalApi.getData() as
      | SystemMailLogApi.MailLogRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.mailLog.missingId'));
      await modalApi.close();
      return;
    }

    modalApi.lock();
    try {
      const loaded = await getMailLog(data.id);
      if (typeof loaded.templateContent !== 'string') {
        ElMessage.error($t('page.system.mailLog.missingContent'));
        await modalApi.close();
        return;
      }
      detail.value = loaded;
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    class="w-[860px]"
    :title="$t('page.system.mailLog.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="detail" class="flex flex-col gap-4 p-2">
      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.mailLog.sendInfo')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.logId')">
          {{ detail.id }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.sendStatus')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_MAIL_SEND_STATUS"
            :value="detail.sendStatus"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.sendTime')">
          {{ detail.sendTime ? formatDateTime(detail.sendTime) : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.createTime')">
          {{ detail.createTime ? formatDateTime(detail.createTime) : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.common.messageId')"
          :span="2"
        >
          {{ detail.sendMessageId || '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.mailLog.mailInfo')"
      >
        <ElDescriptionsItem :label="$t('page.system.mailLog.accountId')">
          {{ detail.accountId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.from')">
          {{ detail.fromMail || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.to')" :span="2">
          <span class="break-all">{{ detail.toMail || '-' }}</span>
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.cc')" :span="2">
          <span class="break-all">{{ detail.ccMail || '-' }}</span>
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.bcc')" :span="2">
          <span class="break-all">{{ detail.bccMail || '-' }}</span>
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.mailLog.templateInfo')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.templateId')">
          {{ detail.templateId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.templateCode')">
          {{ detail.templateCode || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.nickname')">
          {{ detail.templateNickname || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.templateTitle')">
          {{ detail.templateTitle || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.mailLog.params')" :span="2">
          <pre class="whitespace-pre-wrap text-xs leading-5">{{
            formatJson(detail.templateParams)
          }}</pre>
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.common.userInfo')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.userId')">
          {{ detail.userId ?? '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.userType')">
          <DictTag :type="DICT_TYPE.USER_TYPE" :value="detail.userType" />
        </ElDescriptionsItem>
      </ElDescriptions>

      <div class="rounded border p-4">
        <VbenTiptapPreview
          :content="detail.templateContent"
          :min-height="220"
        />
      </div>

      <ElDescriptions
        v-if="detail.sendException"
        :column="1"
        border
        size="small"
        :title="$t('page.system.mailLog.exception')"
      >
        <ElDescriptionsItem :label="$t('page.system.mailLog.error')">
          <pre class="whitespace-pre-wrap text-xs leading-5 text-red-500">{{
            detail.sendException
          }}</pre>
        </ElDescriptionsItem>
      </ElDescriptions>
    </div>
  </Modal>
</template>
