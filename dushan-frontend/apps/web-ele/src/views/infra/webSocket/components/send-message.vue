<script lang="ts" setup>
import type { WebSocketTestContext } from '../composables/use-websocket-test';

import { IconifyIcon } from '@vben/icons';

import { ElButton, ElCard, ElEmpty, ElTag } from 'element-plus';

import { $t } from '#/locales';

const props = defineProps<{
  context: WebSocketTestContext;
}>();

const {
  clearSentLogs,
  formatLogTime,
  getLogTagType,
  getLogTypeText,
  sentLogs,
} = props.context;
</script>

<template>
  <ElCard class="min-h-0" shadow="never">
    <template #header>
      <div class="flex items-center justify-between gap-3">
        <div class="flex items-center gap-2">
          <IconifyIcon icon="lucide:arrow-up" class="size-4 text-warning" />
          <span class="text-base font-medium">
            {{ $t('infraTools.websocket.sentLogs') }}
          </span>
          <ElTag v-if="sentLogs.length > 0" type="warning">
            {{ $t('infraTools.websocket.logCount', [sentLogs.length]) }}
          </ElTag>
        </div>
        <ElButton text type="primary" @click="clearSentLogs">
          {{ $t('infraTools.websocket.clear') }}
        </ElButton>
      </div>
    </template>

    <div class="h-full min-h-0 overflow-y-auto">
      <ElEmpty
        v-if="sentLogs.length === 0"
        :description="$t('infraTools.websocket.emptySentLogs')"
      />
      <div v-else class="space-y-2">
        <div
          v-for="(log, index) in [...sentLogs].reverse()"
          :key="`${log.time}-${index}`"
          class="rounded border border-border bg-background-deep p-3"
        >
          <div class="mb-2 flex items-center justify-between gap-3">
            <ElTag :type="getLogTagType(log.type)" size="small">
              {{ getLogTypeText(log.type) }}
            </ElTag>
            <span class="text-xs text-muted-foreground">
              {{ formatLogTime(log.time) }}
            </span>
          </div>
          <pre class="whitespace-pre-wrap break-words text-sm">{{
            log.message
          }}</pre>
        </div>
      </div>
    </div>
  </ElCard>
</template>
