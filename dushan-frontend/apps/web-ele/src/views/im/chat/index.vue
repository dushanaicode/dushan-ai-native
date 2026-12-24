<script lang="ts" setup>
import { nextTick, ref, watch } from 'vue';

import { Page } from '@vben/common-ui';

import {
  ElAlert,
  ElAvatar,
  ElButton,
  ElEmpty,
  ElInput,
  ElMessage,
  ElTag,
} from 'element-plus';

import { notifyError } from '#/api/error-feedback';
import UserSelectModal from '#/components/user-select/user-select-modal.vue';
import { $t } from '#/locales';

import { useChat } from './use-chat';

defineOptions({ name: 'ImChat' });
const {
  account,
  allowed,
  blocking,
  canSend,
  check,
  connectionTag,
  count,
  current,
  fetching,
  list,
  open,
  pages,
  picker,
  ports,
  reconcile,
  refreshList,
  select,
  send,
  sync,
  syncError,
  total,
  unavailable,
} = useChat();
const feed = ref<HTMLElement>();
watch(
  () => [current.value?.summary.conversationId, current.value?.high] as const,
  async ([id, high], [oldId, oldHigh]) => {
    if (id === oldId && high === oldHigh) return;
    await nextTick();
    if (feed.value) feed.value.scrollTop = feed.value.scrollHeight;
  },
);
async function earlier() {
  const chat = current.value;
  const el = feed.value;
  if (
    !chat ||
    !el ||
    chat.syncing ||
    chat.items.length === 0 ||
    chat.items[0]?.seq === '1'
  )
    return;
  const height = el.scrollHeight;
  await sync(chat, true);
  await nextTick();
  if (current.value === chat) el.scrollTop += el.scrollHeight - height;
}
function scroll() {
  if (feed.value && feed.value.scrollTop === 0 && !current.value?.incomplete)
    void earlier();
}
async function copyOriginal(text: string) {
  if (!navigator.clipboard) {
    ElMessage.error($t('page.im.copyFailed'));
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success($t('page.im.copied'));
  } catch (error) {
    if (!(error instanceof DOMException)) throw error;
    ElMessage.error($t('page.im.copyFailed'));
  }
}
function restore() {
  const chat = current.value;
  const pending = blocking.value;
  if (chat && pending?.state === 'failed') {
    chat.draft = pending.request.text;
    chat.pending.delete(pending.request.requestId);
  }
}
function time(value: string) {
  return new Date(value + 'Z').toLocaleString(undefined, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}
</script>

<template>
  <Page auto-content-height>
    <ElEmpty
      v-if="!allowed || unavailable"
      :description="$t('page.im.denied')"
    />
    <section
      v-else
      class="bg-card grid h-full min-h-0 grid-cols-[minmax(130px,29%)_minmax(0,1fr)] overflow-hidden rounded-lg border"
    >
      <aside class="flex min-h-0 flex-col border-r">
        <div
          class="flex flex-wrap items-center justify-between gap-2 border-b p-4"
        >
          <h1 class="text-base font-medium">{{ $t('page.im.title') }}</h1>
          <ElButton type="primary" @click="picker = true">
            {{ $t('page.im.new') }}
          </ElButton>
        </div>
        <div class="min-h-0 flex-1 overflow-y-auto p-2">
          <ElButton
            v-for="row in list"
            :key="row.conversationId"
            text
            :bg="current?.summary.conversationId === row.conversationId"
            :aria-pressed="
              current?.summary.conversationId === row.conversationId
            "
            :type="
              current?.summary.conversationId === row.conversationId
                ? 'primary'
                : 'default'
            "
            class="mb-1 ml-0! h-auto! w-full justify-start! [&>span]:min-w-0 [&>span]:gap-2"
            @click="select(row)"
          >
            <ElAvatar :size="32" class="shrink-0">
              {{ Array.from(row.peerNickname)[0] }}
            </ElAvatar>
            <span class="truncate">{{ row.peerNickname }}</span>
          </ElButton>
          <p
            v-if="list.length === 0 && !fetching"
            class="text-muted-foreground px-2 py-8 text-center text-sm"
          >
            {{ $t('page.im.empty') }}
          </p>
          <ElButton
            v-if="list.length < total"
            link
            class="w-full"
            :loading="fetching"
            @click="
              pages++;
              refreshList();
            "
          >
            {{ $t('page.im.more') }}
          </ElButton>
        </div>
        <div
          class="text-muted-foreground flex flex-wrap items-center justify-between gap-2 border-t p-3 text-xs"
        >
          <ElTag v-if="connectionTag" :type="connectionTag.type" effect="plain">
            {{ connectionTag.label }}
          </ElTag>
          <ElButton link type="primary" @click="reconcile">
            {{ $t('page.im.sync') }}
          </ElButton>
        </div>
      </aside>
      <main class="flex min-h-0 min-w-0 flex-col">
        <ElAlert
          v-if="syncError || current?.incomplete"
          type="warning"
          :closable="false"
          show-icon
        >
          {{ $t('page.im.incomplete') }}
          <ElButton link type="primary" @click="reconcile">
            {{ $t('page.im.retry') }}
          </ElButton>
        </ElAlert>
        <p v-if="current?.verifying" role="status" class="p-4 text-center">
          {{ $t('page.im.checking') }}
        </p>
        <template v-else-if="current">
          <h2 class="truncate border-b px-5 py-5 text-base font-medium">
            {{ current.summary.peerNickname }}
          </h2>
          <div
            ref="feed"
            class="bg-muted/40 min-h-0 flex-1 overflow-y-auto px-5 py-3"
            @scroll.passive="scroll"
          >
            <div
              v-if="current.items[0] && current.items[0].seq !== '1'"
              class="text-center"
            >
              <ElButton
                link
                type="primary"
                :loading="current.syncing"
                @click="earlier"
              >
                {{ $t('page.im.earlier') }}
              </ElButton>
            </div>
            <p
              v-if="current.loaded && current.items.length === 0"
              class="text-muted-foreground mt-8 text-center text-sm"
            >
              {{ $t('page.im.first') }}
            </p>
            <article
              v-for="item in current.items"
              :key="item.messageId"
              :data-message-id="item.messageId"
              :data-seq="item.seq"
              class="my-4 flex flex-col gap-1"
              :class="item.senderId === account ? 'items-end' : 'items-start'"
            >
              <time class="text-muted-foreground text-xs">{{
                time(item.createTime)
              }}</time>
              <p
                class="max-w-[78%] whitespace-pre-wrap rounded-xl px-4 py-2.5 leading-6 [overflow-wrap:anywhere]"
                :class="
                  item.senderId === account
                    ? 'bg-primary text-primary-foreground rounded-tr-sm'
                    : 'bg-card rounded-tl-sm border'
                "
              >
                {{ item.text }}
              </p>
            </article>
          </div>
          <div class="border-t p-4">
            <div
              v-if="current.pending.size > 0"
              class="mb-2 max-h-28 overflow-y-auto"
            >
              <div
                v-for="[id, pending] in current.pending"
                :key="id"
                class="flex flex-wrap items-center justify-end gap-2 text-sm"
                role="status"
              >
                <span class="truncate">{{ pending.request.text }}</span>
                <span class="shrink-0">{{
                  pending.notFound
                    ? $t('page.im.notFound')
                    : $t(`page.im.${pending.state}`)
                }}</span>
                <ElButton
                  v-if="pending.state === 'unknown'"
                  link
                  type="primary"
                  @click="check(current, pending)"
                >
                  {{ $t('page.im.check') }}
                </ElButton>
                <template v-if="pending.notFound">
                  <ElButton link @click="copyOriginal(pending.request.text)">
                    {{ $t('page.im.copyOriginal') }}
                  </ElButton>
                  <ElButton
                    link
                    type="primary"
                    :disabled="!!blocking"
                    @click="send(pending)"
                  >
                    {{ $t('page.im.retryOriginal') }}
                  </ElButton>
                </template>
                <template v-if="pending.state === 'failed'">
                  <ElButton link @click="restore">
                    {{ $t('page.im.edit') }}
                  </ElButton>
                  <ElButton link type="primary" @click="send()">
                    {{ $t('page.im.retry') }}
                  </ElButton>
                </template>
              </div>
            </div>
            <ElInput
              v-model="current.draft"
              type="textarea"
              resize="none"
              :rows="3"
              :disabled="!!blocking || !current.loaded"
              :placeholder="$t('page.im.placeholder')"
              @keydown.ctrl.enter.prevent="send()"
            />
            <div class="mt-3 flex items-center justify-end gap-4">
              <span
                class="text-xs"
                :class="
                  count > 2000 ? 'text-destructive' : 'text-muted-foreground'
                "
              >
                {{ count }} / 2000
              </span>
              <ElButton type="primary" :disabled="!canSend" @click="send()">
                {{ $t('page.im.send') }}
              </ElButton>
            </div>
          </div>
        </template>
        <div v-else class="flex h-full items-center justify-center">
          <ElEmpty :description="$t('page.im.start')">
            <ElButton type="primary" plain @click="picker = true">
              {{ $t('page.im.new') }}
            </ElButton>
          </ElEmpty>
        </div>
      </main>
      <UserSelectModal
        v-if="picker"
        v-model:visible="picker"
        :ports="ports"
        :multiple="false"
        show-dept-filter
        @confirm="open"
        @error="notifyError"
      />
    </section>
  </Page>
</template>
