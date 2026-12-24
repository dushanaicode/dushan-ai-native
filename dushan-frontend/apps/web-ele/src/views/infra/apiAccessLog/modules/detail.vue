<script lang="ts" setup>
import type { InfraApiAccessLogApi } from '#/api/infra/api-access-log';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElMessage } from 'element-plus';

import { useDescription } from '#/components';
import { $t } from '#/locales';

import { useDetailSchema } from '../data';

defineOptions({ name: 'InfraApiAccessLogDetail' });

const detail = ref<InfraApiAccessLogApi.ApiAccessLogRespVO>();

const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 2,
    labelStyle: { width: '120px' },
    layout: 'horizontal',
    size: 'small',
  },
  data: detail,
  schema: useDetailSchema(),
});

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen: boolean) {
    if (!isOpen) {
      detail.value = undefined;
      return;
    }

    const data = modalApi.getData() as
      | InfraApiAccessLogApi.ApiAccessLogRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      ElMessage.error($t('page.infra.apiLog.missingLogId'));
      await modalApi.close();
      return;
    }

    if (typeof data.duration !== 'number' || !Number.isFinite(data.duration)) {
      ElMessage.error($t('page.infra.apiAccessLog.invalidDetailDuration'));
      await modalApi.close();
      return;
    }

    detail.value = data;
  },
});
</script>

<template>
  <Modal
    class="w-1/2"
    :title="$t('page.infra.apiAccessLog.detailTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <Descriptions v-if="detail" :data="detail" class="mx-4" />
  </Modal>
</template>
