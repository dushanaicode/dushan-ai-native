<script lang="ts" setup>
import type { AiChatApi } from '#/api/ai/chat';

import { computed, onScopeDispose, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton } from 'element-plus';

import { $t } from '#/locales';

import ActionPreview from './action-preview.vue';

const props = defineProps<{
  approve: boolean;
  busy: boolean;
  reject: boolean;
}>();
const emit = defineEmits<{
  decide: [action: AiChatApi.Action, decision: 'approve' | 'reject'];
  openChange: [open: boolean];
}>();
const action = shallowRef<AiChatApi.Action>();
const now = ref(Date.now());
const rejectOnly = ref(false);
let timer: ReturnType<typeof setInterval>;
const seconds = computed(() =>
  action.value
    ? Math.max(
        0,
        Math.ceil(
          (Date.parse(action.value.expiresAt + 'Z') - now.value) / 1000,
        ),
      )
    : 0,
);
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onBeforeClose: () => !props.busy,
  onOpenChange(open) {
    emit('openChange', open);
    if (open)
      timer = setInterval(() => {
        now.value = Date.now();
      }, 500);
    else {
      clearInterval(timer);
      action.value = undefined;
    }
  },
});
onScopeDispose(() => clearInterval(timer));
defineExpose({
  open(item: AiChatApi.Action, approvalDenied: boolean) {
    rejectOnly.value = approvalDenied;
    action.value = item;
    now.value = Date.now();
    modal.open();
  },
  close() {
    void modal.close();
  },
});
</script>

<template>
  <Modal
    :title="$t('ai.checkChanges')"
    class="w-[min(580px,calc(100vw-2rem))]"
    :show-confirm-button="false"
    :show-cancel-button="false"
  >
    <div v-if="action" class="flex flex-col gap-3 wrap-anywhere">
      <ActionPreview :action="action" technical>
        <div class="flex flex-wrap justify-between gap-2">
          <span class="text-base font-medium">{{ action.summary }}</span>
          <span>{{
            seconds ? $t('ai.expires', [seconds]) : $t('ai.expired')
          }}</span>
        </div>
        <ElAlert
          type="warning"
          :title="action.caution ?? $t('ai.verifyTarget')"
          :description="
            action.caution === null ? undefined : $t('ai.verifyTarget')
          "
          :closable="false"
        />
        <ElAlert
          v-if="action.routeKey.startsWith('DELETE ')"
          type="error"
          :closable="false"
          :title="$t('ai.deleteTarget')"
          show-icon
        />
      </ActionPreview>
    </div>
    <template #footer>
      <div v-if="action" class="flex w-full flex-wrap justify-end gap-3">
        <ElButton
          v-if="reject"
          :disabled="busy || !seconds"
          @click="emit('decide', action, 'reject')"
        >
          {{ $t('ai.reject') }}
        </ElButton>
        <ElButton
          v-if="approve && !rejectOnly"
          type="primary"
          :loading="busy"
          :disabled="!seconds"
          @click="emit('decide', action, 'approve')"
        >
          {{ $t('ai.approve') }}
        </ElButton>
      </div>
    </template>
  </Modal>
</template>
