<script lang="ts" setup>
import type { Agent } from '#/api/im/service';

import { onMounted } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElRadio, ElRadioGroup } from 'element-plus';

import { $t } from '#/locales';

defineProps<{ blocked: boolean; choices: Agent[] }>();
const emit = defineEmits<{ cancel: []; confirm: [] }>();
const recipient = defineModel<string | undefined>('recipient', {
  required: true,
});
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
    :title="$t('page.im.service.handoff')"
    :confirm-text="$t('page.im.service.confirmTransfer')"
    :cancel-text="$t('page.im.service.cancel')"
    :confirm-disabled="blocked || !recipient"
  >
    <div class="mx-4">
      <template v-if="choices.length > 0">
        <p class="mb-3">{{ $t('page.im.service.choose') }}</p>
        <ElRadioGroup v-model="recipient" class="w-full">
          <ElRadio
            v-for="agent in choices"
            :key="agent.agentId"
            :value="agent.agentId"
            class="w-full"
          >
            {{ agent.name }} ·
            {{ $t('page.im.service.remaining', { count: agent.remaining }) }}
          </ElRadio>
        </ElRadioGroup>
      </template>
      <p v-else>{{ $t('page.im.service.noAgent') }}</p>
    </div>
  </Modal>
</template>
