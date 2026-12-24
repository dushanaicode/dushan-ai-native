<script lang="ts" setup>
import { onMounted } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { $t } from '#/locales';

defineProps<{ activeCount: number | undefined; disabled: boolean }>();
const emit = defineEmits<{ cancel: []; confirm: [] }>();
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onOpenChange(open) {
    if (!open) emit('cancel');
  },
  onConfirm: () => emit('confirm'),
});
onMounted(() => modal.open());
</script>
<template>
  <Modal
    class="w-[min(440px,calc(100vw-2rem))]"
    :title="$t('page.im.service.offline')"
    :confirm-text="$t('page.im.service.confirmOffline')"
    :cancel-text="$t('page.im.service.cancel')"
    :confirm-disabled="disabled"
  >
    <div class="mx-4">
      {{ $t('page.im.service.offlineConfirm', { count: activeCount }) }}
    </div>
  </Modal>
</template>
