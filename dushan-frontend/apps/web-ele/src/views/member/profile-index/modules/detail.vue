<script lang="ts" setup>
import type { MemberProfileIndexApi } from '#/api/member/profile-index';

import { onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { getMemberProfileIndex } from '#/api/member/profile-index';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { useDetailSchema } from '../data';

defineOptions({ name: 'MemberProfileIndexDetail' });

const detail = ref<MemberProfileIndexApi.ProfileIndexRespVO>();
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
      | MemberProfileIndexApi.ProfileIndexRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.profileIndex.detailMissingId');
      ElMessage.error(loadError.value);
      return;
    }

    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ loading: true });
    try {
      const resp = await getMemberProfileIndex(data.id.trim(), {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted) return;
      detail.value = resp;
    } catch {
      if (currentController.signal.aborted) return;
      loadError.value = $t('page.member.profileIndex.loadError');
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
    class="w-[min(780px,calc(100vw-2rem))]"
    :title="$t('page.member.profileIndex.detailTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="loadError" class="mb-4">
      <ElAlert :closable="false" :title="loadError" show-icon type="error" />
    </div>
    <Descriptions v-if="detail" :data="detail" />
  </Modal>
</template>
