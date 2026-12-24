<script setup lang="ts">
import type { NotificationRuntime } from '../services/notifications/runtime';

import { computed, ref, shallowRef, watch } from 'vue';
import { useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import { Bell } from '@vben/icons';
import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElBadge,
  ElButton,
  ElEmpty,
  ElPopover,
  ElScrollbar,
} from 'element-plus';

import { takeErrorMessage } from '#/api/error-feedback';
import { useSessionOperation } from '#/services/session/operation';

import NotificationContent from './notification-content.vue';

const props = defineProps<{ runtime: NotificationRuntime }>();
const operation = useSessionOperation();
const router = useRouter();
const visible = ref(false);
const selectedId = ref<string>();
const localError = shallowRef<unknown>();
const failure = ref('');
watch(
  () => localError.value ?? props.runtime.error,
  (error) => {
    failure.value = error
      ? takeErrorMessage(error, $t('utils.notification.failed'))
      : '';
  },
  { immediate: true },
);
const selected = computed(() =>
  props.runtime.notifications.find((item) => item.id === selectedId.value),
);
const [Modal, modal] = useVbenModal({ footer: false });
watch(selected, (item) => {
  if (!item) modal.close();
});
async function run(action: () => Promise<void>) {
  if (!operation.isCurrent()) return;
  localError.value = undefined;
  try {
    await action();
  } catch (error) {
    if (!(error instanceof DOMException && error.name === 'AbortError'))
      localError.value = error;
  }
}
function viewAll() {
  visible.value = false;
  void router.push({ name: 'MyNoticeMessage' });
}
function open(id: string) {
  if (!operation.isCurrent()) return;
  selectedId.value = id;
  visible.value = false;
  modal.open();
  void run(() => props.runtime.markRead(id));
}
</script>

<template>
  <ElPopover
    v-model:visible="visible"
    trigger="click"
    :width="360"
    @show="run(() => runtime.ensure())"
  >
    <template #reference>
      <ElButton text circle :aria-label="$t('utils.notification.title')">
        <ElBadge
          :value="runtime.unreadCount"
          :hidden="runtime.unreadCount === 0"
          :max="99"
        >
          <Bell class="size-5" />
        </ElBadge>
      </ElButton>
    </template>
    <div class="flex items-center justify-between">
      <strong>{{ $t('utils.notification.title') }}</strong>
      <ElButton
        text
        :disabled="runtime.unreadCount === 0"
        @click="run(() => runtime.markAllRead())"
      >
        <span>{{ $t('utils.notification.readAll') }}</span>
      </ElButton>
    </div>
    <ElAlert
      v-if="failure && visible"
      type="error"
      :title="failure"
      :closable="false"
    />
    <ElScrollbar max-height="400px" :aria-busy="runtime.loading">
      <ElEmpty
        v-if="runtime.notifications.length === 0"
        :description="$t('utils.notification.empty')"
        :image-size="48"
      />
      <button
        v-for="item in runtime.notifications"
        :key="item.id"
        type="button"
        class="hover:bg-accent flex w-full flex-col gap-1 border-b p-3 text-left"
        @click="open(item.id)"
      >
        <span :class="{ 'font-semibold': !item.isRead }">{{ item.title }}</span>
        <time class="text-muted-foreground text-xs">{{
          formatDateTime(item.createTime)
        }}</time>
      </button>
    </ElScrollbar>
    <ElButton
      text
      :loading="runtime.loading"
      @click="run(() => runtime.refresh())"
    >
      <span>{{ $t('utils.notification.refresh') }}</span>
    </ElButton>
    <ElButton text @click="viewAll">
      <span>{{ $t('utils.notification.viewAll') }}</span>
    </ElButton>
  </ElPopover>
  <Modal :title="selected?.title">
    <ElAlert v-if="failure" type="error" :title="failure" :closable="false" />
    <template v-if="selected">
      <time>{{ formatDateTime(selected.createTime) }}</time>
      <NotificationContent :content="selected.content" />
      <ElButton
        v-if="!selected.isRead"
        text
        @click="run(() => runtime.markRead(selected!.id))"
      >
        <span>{{ $t('utils.notification.read') }}</span>
      </ElButton>
    </template>
  </Modal>
</template>
