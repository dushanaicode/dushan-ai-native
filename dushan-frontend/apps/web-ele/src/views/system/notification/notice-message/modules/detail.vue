<script lang="ts" setup>
import type { SystemNoticeMessageApi } from '#/api/system/notification/notice-message';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { VbenTiptapPreview } from '@vben/plugins/tiptap';
import { formatDateTime } from '@vben/utils';

import {
  ElAvatar,
  ElDescriptions,
  ElDescriptionsItem,
  ElMessage,
} from 'element-plus';

import { getMyNoticeMessage } from '#/api/system/notification/notice-message';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';

defineOptions({ name: 'SystemNoticeMessageDetail' });

const detail = ref<SystemNoticeMessageApi.NoticeMessageRespVO>();
const publisherInfo = computed(() => detail.value?.publisherInfo || {});

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      detail.value = undefined;
      return;
    }

    const data = modalApi.getData() as
      | SystemNoticeMessageApi.NoticeMessageRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.message.missingId'));
      await modalApi.close();
      return;
    }

    modalApi.lock();
    try {
      detail.value = await getMyNoticeMessage(data.id);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    class="w-[760px]"
    :title="$t('page.system.message.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="detail" class="flex flex-col gap-4 p-2">
      <div class="flex items-center gap-3">
        <ElAvatar :size="40" :src="publisherInfo.avatar">
          {{
            publisherInfo.nickname?.slice(0, 1) ||
            $t('page.system.message.systemInitial')
          }}
        </ElAvatar>
        <div class="min-w-0 flex-1">
          <div class="truncate text-base font-medium">
            {{ detail.noticeTitle }}
          </div>
          <div class="mt-1 text-sm text-muted-foreground">
            {{
              publisherInfo.nickname ||
              publisherInfo.username ||
              $t('page.system.message.system')
            }}
            <span class="mx-2">/</span>
            {{ detail.createTime ? formatDateTime(detail.createTime) : '-' }}
          </div>
        </div>
      </div>

      <ElDescriptions :column="2" border size="small">
        <ElDescriptionsItem :label="$t('page.system.common.messageId')">
          {{ detail.id }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.id')">
          {{ detail.noticeId }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.notice.type')">
          <DictTag
            :type="DICT_TYPE.SYSTEM_NOTICE_TYPE"
            :value="detail.noticeType"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.message.readStatus')">
          <DictTag
            :type="DICT_TYPE.INFRA_BOOLEAN_STRING"
            :value="detail.readStatus"
          />
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.message.readTime')">
          {{ detail.readTime ? formatDateTime(detail.readTime) : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('page.system.common.createTime')">
          {{ detail.createTime ? formatDateTime(detail.createTime) : '-' }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <div class="rounded border p-4">
        <VbenTiptapPreview
          :content="detail.noticeContent || ''"
          :min-height="180"
        />
      </div>
    </div>
  </Modal>
</template>
