<script lang="ts" setup>
import type { SystemSocialUserApi } from '#/api/system/social/user';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElMessage } from 'element-plus';

import { getSocialProviderTypes } from '#/api/system/social/client';
import { getSocialUser } from '#/api/system/social/user';
import { useDescription } from '#/components';

import { useDetailSchema } from '../data';

defineOptions({ name: 'SystemSocialUserDetail' });

const detail = ref<SystemSocialUserApi.SocialUserRespVO>();
const providerNameMap = ref<Record<number, string>>({});

function formatSocialProviderName(type?: number) {
  if (type === undefined || type === null) return '-';
  return providerNameMap.value[type] ?? String(type);
}

const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 2,
    labelStyle: { width: '160px' },
    layout: 'horizontal',
    size: 'small',
  },
  data: detail,
  schema: useDetailSchema(formatSocialProviderName),
});

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      detail.value = undefined;
      return;
    }

    const data = modalApi.getData() as
      | SystemSocialUserApi.SocialUserRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.system.socialUser.missingId'));
      await modalApi.close();
      return;
    }

    modalApi.lock();
    try {
      const [userDetail, providers] = await Promise.all([
        getSocialUser(data.id),
        getSocialProviderTypes(),
      ]);
      providerNameMap.value = Object.fromEntries(
        providers.map((item) => [item.type, item.name]),
      );
      detail.value = userDetail;
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    class="w-1/2"
    :title="$t('page.system.socialUser.detail')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <Descriptions :data="detail" class="mx-4" />
  </Modal>
</template>
