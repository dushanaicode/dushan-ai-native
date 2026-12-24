<script lang="ts" setup>
import type { MemberExperienceRecordApi } from '#/api/member/experience-record';

import { onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { getMemberExperienceRecord } from '#/api/member/experience-record';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { useDetailSchema } from '../data';

defineOptions({ name: 'MemberExperienceRecordDetail' });

const detail = ref<MemberExperienceRecordApi.ExperienceRecordRespVO>();
const loadError = ref('');
let loadController: AbortController | null = null;

function abortLoad() {
  loadController?.abort();
  loadController = null;
}

onUnmounted(abortLoad);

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
  async onOpenChange(isOpen) {
    abortLoad();
    detail.value = undefined;
    loadError.value = '';
    if (!isOpen) {
      modalApi.setState({ loading: false });
      return;
    }
    const data = modalApi.getData() as
      | MemberExperienceRecordApi.ExperienceRecordRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.experienceRecord.missingId');
      ElMessage.error(loadError.value);
      return;
    }

    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ loading: true });
    try {
      const resp = await getMemberExperienceRecord(data.id.trim(), {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted) return;
      detail.value = resp;
    } catch {
      if (currentController.signal.aborted) return;
      loadError.value = $t('page.member.experienceRecord.loadError');
      ElMessage.error(loadError.value);
    } finally {
      if (loadController === currentController) {
        loadController = null;
        modalApi.setState({ loading: false });
      }
    }
  },
});
</script>

<template>
  <Modal
    class="w-[min(760px,calc(100vw-2rem))]"
    :title="$t('page.member.experienceRecord.detailTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="loadError" class="mb-4">
      <ElAlert :closable="false" :title="loadError" show-icon type="error" />
    </div>
    <Descriptions v-if="detail" :data="detail" />
  </Modal>
</template>
