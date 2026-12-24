<script lang="ts" setup>
import type { WebSocketTestContext } from '../composables/use-websocket-test';

import { computed } from 'vue';

import { IconifyIcon } from '@vben/icons';

import {
  ElAlert,
  ElButton,
  ElCard,
  ElDescriptions,
  ElDescriptionsItem,
  ElInput,
  ElOption,
  ElSelect,
  ElTag,
  ElTooltip,
} from 'element-plus';

import { $t } from '#/locales';

const props = defineProps<{
  context: WebSocketTestContext;
}>();

const {
  applyPreset,
  broadcastMessage,
  canDisconnect,
  canQuery,
  canSend,
  connectWebSocket,
  connectionUrl,
  copyConnectionUrl,
  directMessage,
  disconnectWebSocket,
  isConnected,
  loadUsers,
  presets,
  refreshStatus,
  selectedPreset,
  selectedUserId,
  sendBroadcast,
  sendDirectMessage,
  sending,
  sendToUser,
  statusInfo,
  statusLoadError,
  statusLoadState,
  statusLoading,
  targetUserMessage,
  targetUserType,
  userLoadError,
  userLoading,
  users,
  wsLastError,
  wsStatus,
} = props.context;

const statusText = computed(() =>
  $t(`infraTools.websocket.wsStatus.${wsStatus.value}`),
);

const statusType = computed(() => {
  if (wsStatus.value === 'open') {
    return 'success';
  }
  if (
    ['backoff', 'connecting', 'recovering', 'ticket'].includes(wsStatus.value)
  ) {
    return 'warning';
  }
  if (wsStatus.value === 'exhausted') {
    return 'danger';
  }
  return 'info';
});

const isStatusLoaded = computed(
  () => statusLoadState.value === 'loaded' && statusInfo.value !== undefined,
);

const unknownStatusText = computed(() => {
  switch (statusLoadState.value) {
    case 'error': {
      return $t('infraTools.websocket.statusError');
    }
    case 'loading': {
      return $t('infraTools.websocket.statusLoading');
    }
    case 'unauthorized': {
      return $t('infraTools.websocket.statusUnauthorized');
    }
    default: {
      return $t('infraTools.websocket.statusUnknown');
    }
  }
});

const unknownStatusTagType = computed(() => {
  if (statusLoadState.value === 'error') {
    return 'danger';
  }
  if (statusLoadState.value === 'unauthorized') {
    return 'warning';
  }
  return 'info';
});
</script>

<template>
  <ElCard class="min-h-0" shadow="never">
    <template #header>
      <div class="flex items-center justify-between gap-3">
        <span class="text-base font-medium">
          {{ $t('infraTools.websocket.controlCenter') }}
        </span>
        <ElTag :type="statusType">{{ statusText }}</ElTag>
      </div>
    </template>

    <div class="space-y-4 overflow-y-auto pr-1">
      <ElAlert
        v-if="statusLoadError"
        :closable="false"
        :title="statusLoadError"
        show-icon
        type="error"
      />

      <ElDescriptions :column="1" border size="small">
        <ElDescriptionsItem :label="$t('infraTools.websocket.serviceEnabled')">
          <ElTag
            v-if="isStatusLoaded && statusInfo"
            :type="statusInfo.enabled ? 'success' : 'danger'"
          >
            {{
              statusInfo.enabled
                ? $t('infraTools.websocket.yes')
                : $t('infraTools.websocket.no')
            }}
          </ElTag>
          <ElTag v-else :type="unknownStatusTagType">
            {{ unknownStatusText }}
          </ElTag>
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('infraTools.websocket.servicePath')">
          {{ isStatusLoaded && statusInfo ? statusInfo.path : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('infraTools.websocket.senderType')">
          {{ isStatusLoaded && statusInfo ? statusInfo.sender_type : '-' }}
        </ElDescriptionsItem>
        <ElDescriptionsItem :label="$t('infraTools.websocket.loginRequired')">
          <template v-if="isStatusLoaded && statusInfo">
            {{
              statusInfo.login_required
                ? $t('infraTools.websocket.enabled')
                : $t('infraTools.websocket.disabled')
            }}
          </template>
          <span v-else class="text-muted-foreground">
            {{ unknownStatusText }}
          </span>
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('infraTools.websocket.activeConnections')"
        >
          <template v-if="isStatusLoaded && statusInfo">
            {{ statusInfo.active_connections }}
          </template>
          <span v-else class="text-muted-foreground">
            {{ unknownStatusText }}
          </span>
        </ElDescriptionsItem>
        <ElDescriptionsItem
          v-if="wsLastError"
          :label="$t('infraTools.websocket.lastError')"
        >
          <ElTag type="danger">{{ wsLastError }}</ElTag>
        </ElDescriptionsItem>
      </ElDescriptions>

      <div class="space-y-2">
        <div class="text-sm font-medium">
          {{ $t('infraTools.websocket.connectionUrlLabel') }}
        </div>
        <div class="flex gap-2">
          <ElInput :model-value="connectionUrl" readonly />
          <ElTooltip
            :content="$t('infraTools.websocket.copyUrlTooltip')"
            placement="top"
          >
            <ElButton circle type="primary" @click="copyConnectionUrl">
              <IconifyIcon icon="lucide:copy" class="size-4" />
            </ElButton>
          </ElTooltip>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <ElButton
            :disabled="isConnected"
            :loading="wsStatus === 'connecting'"
            type="primary"
            @click="connectWebSocket"
          >
            {{ $t('infraTools.websocket.connect') }}
          </ElButton>
          <ElButton
            :disabled="!canDisconnect"
            type="danger"
            @click="disconnectWebSocket"
          >
            {{ $t('infraTools.websocket.disconnect') }}
          </ElButton>
          <ElButton
            :disabled="!canQuery"
            :loading="statusLoading"
            @click="refreshStatus"
          >
            {{ $t('infraTools.websocket.refresh') }}
          </ElButton>
        </div>
      </div>

      <div class="space-y-2">
        <div class="text-sm font-medium">
          {{ $t('infraTools.websocket.directMessage') }}
        </div>
        <ElSelect
          v-model="selectedPreset"
          class="w-full"
          @change="(value) => applyPreset(value as string)"
        >
          <ElOption
            v-for="preset in presets"
            :key="preset.value"
            :label="$t(preset.labelKey)"
            :value="preset.value"
          />
        </ElSelect>
        <ElInput v-model="directMessage" :rows="6" type="textarea" />
        <ElButton
          :disabled="!isConnected"
          class="w-full"
          type="primary"
          @click="sendDirectMessage"
        >
          {{ $t('infraTools.websocket.sendDirectMessage') }}
        </ElButton>
      </div>

      <div class="space-y-2">
        <div class="text-sm font-medium">
          {{ $t('infraTools.websocket.httpBroadcast') }}
        </div>
        <ElInput v-model="broadcastMessage" :rows="6" type="textarea" />
        <ElButton
          :disabled="!canSend"
          :loading="sending"
          class="w-full"
          type="warning"
          @click="sendBroadcast"
        >
          {{ $t('infraTools.websocket.sendBroadcast') }}
        </ElButton>
      </div>

      <div class="space-y-2">
        <div class="text-sm font-medium">
          {{ $t('infraTools.websocket.httpDirect') }}
        </div>
        <div class="grid grid-cols-2 gap-2">
          <ElSelect v-model="targetUserType">
            <ElOption
              :value="2"
              :label="$t('infraTools.websocket.adminUserType')"
            />
          </ElSelect>
          <ElSelect
            v-model="selectedUserId"
            :loading="userLoading"
            clearable
            filterable
            :placeholder="$t('infraTools.websocket.selectUserPlaceholder')"
          >
            <ElOption
              v-for="user in users"
              :key="user.id"
              :label="user.nickname"
              :value="user.id"
            />
          </ElSelect>
        </div>
        <div v-if="userLoadError" class="space-y-2">
          <ElAlert
            :closable="false"
            :title="userLoadError"
            show-icon
            type="error"
          />
          <ElButton :loading="userLoading" size="small" @click="loadUsers">
            {{ $t('infraTools.websocket.retryLoadUsers') }}
          </ElButton>
        </div>
        <ElInput v-model="targetUserMessage" :rows="6" type="textarea" />
        <ElButton
          :disabled="!canSend"
          :loading="sending"
          class="w-full"
          type="success"
          @click="sendToUser"
        >
          {{ $t('infraTools.websocket.sendToUser') }}
        </ElButton>
      </div>
    </div>
  </ElCard>
</template>
