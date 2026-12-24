<script lang="ts" setup>
import type { MemberPointRecordApi } from '#/api/member/point-record';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useDescription } from '#/components';
import { $t } from '#/locales';

import { useDetailSchema } from '../data';

defineOptions({ name: 'MemberPointRecordDetail' });

const detail = ref<MemberPointRecordApi.PointRecordRespVO>();
const loadError = ref('');

const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 2,
    labelStyle: { width: '120px' },
    layout: 'horizontal',
  },
  data: detail,
  schema: useDetailSchema(),
});

const [Modal, modalApi] = useVbenModal({
  onOpenChange(isOpen) {
    detail.value = undefined;
    loadError.value = '';
    if (!isOpen) {
      return;
    }
    const data = modalApi.getData() as
      | MemberPointRecordApi.PointRecordRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.pointRecord.missingId');
      ElMessage.error(loadError.value);
      return;
    }
    detail.value = data;
  },
});
</script>

<template>
  <Modal
    class="w-[min(760px,calc(100vw-2rem))]"
    :title="$t('page.member.pointRecord.detailTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="loadError" class="mb-4">
      <ElAlert :closable="false" :title="loadError" show-icon type="error" />
    </div>
    <Descriptions v-if="detail" :data="detail" />
  </Modal>
</template>
