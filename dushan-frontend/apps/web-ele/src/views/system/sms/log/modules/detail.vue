<script lang="ts" setup>
import type { SystemSmsLogApi } from '#/api/system/sms/log';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import { ElDescriptions, ElDescriptionsItem, ElMessage } from 'element-plus';

import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';

defineOptions({ name: 'SystemSmsLogDetail' });

const detail = ref<SystemSmsLogApi.SmsLogRespVO>();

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

    const data = modalApi.getData() as SystemSmsLogApi.SmsLogRespVO | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.smsLog.missingId'));
      await modalApi.close();
      return;
    }

    detail.value = data;
  },
});
</script>

<template>
  <Modal
    class="w-[860px]"
    :title="$t('page.system.smsLog.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="detail" class="flex flex-col gap-4 p-2">
      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.smsLog.info')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.logId')">
          {{ detail.id }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.member.user.mobile')">
          {{ detail.mobile }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsChannel.entity')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_SMS_CHANNEL_CODE"
            :value="detail.channelCode"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.channelId')">
          {{ detail.channelId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.templateId')">
          {{ detail.templateId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.templateCode')">
          {{ detail.templateCode }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsTemplate.type')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_SMS_TEMPLATE_TYPE"
            :value="detail.templateType"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.apiTemplateId')">
          {{ detail.apiTemplateId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.body')" :span="2">
          {{ detail.templateContent }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.params')" :span="2">
          <pre class="whitespace-pre-wrap text-xs leading-5">{{
            formatJson(detail.templateParams)
          }}</pre>
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.smsLog.sendResult')"
      >
        <ElDescriptionsItem :label="$t('page.system.common.sendStatus')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_SMS_SEND_STATUS"
            :value="detail.sendStatus"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.sendTime')">
          {{ detail.sendTime ? formatDateTime(detail.sendTime) : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.sendCode')">
          {{ detail.apiSendCode || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.sendMessage')">
          {{ detail.apiSendMsg || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.smsLog.requestId')"
          :span="2"
        >
          <span class="break-all">{{ detail.apiRequestId || '-' }}</span>
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('page.system.smsLog.serialNo')"
          :span="2"
        >
          <span class="break-all">{{ detail.apiSerialNo || '-' }}</span>
        </ElDescriptionsItem>
      </ElDescriptions>

      <ElDescriptions
        :column="2"
        border
        size="small"
        :title="$t('page.system.smsLog.receiptResult')"
      >
        <ElDescriptionsItem :label="$t('page.system.smsLog.receiveStatus')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_SMS_RECEIVE_STATUS"
            :value="detail.receiveStatus"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.receiveTime')">
          {{ detail.receiveTime ? formatDateTime(detail.receiveTime) : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.receiveCode')">
          {{ detail.apiReceiveCode || '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.smsLog.receiveMessage')">
          {{ detail.apiReceiveMsg || '-' }}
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
        <ElDescriptionsItem :label="$t('page.system.common.createTime')">
          {{ detail.createTime ? formatDateTime(detail.createTime) : '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>
    </div>
  </Modal>
</template>
