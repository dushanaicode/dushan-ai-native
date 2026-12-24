<script setup lang="ts">
import type { Item, Serving } from '#/api/im/service';

import { computed, nextTick, ref, watch } from 'vue';

import { Page } from '@vben/common-ui';

import { ElButton, ElEmpty, ElInput, ElPagination, ElTag } from 'element-plus';

import { $t } from '#/locales';

import EndModal from './modules/end.vue';
import OfflineModal from './modules/offline.vue';
import TransferModal from './modules/transfer.vue';
import { useService } from './use-service';

defineOptions({ name: 'ImService' });
const {
  allowed,
  act,
  board,
  blocked,
  busy,
  check,
  choices,
  choosing,
  connectionTag,
  current,
  draft,
  first,
  isPending,
  items,
  loadAgents,
  loading,
  notice,
  page,
  pending,
  refresh,
  select,
  shift,
  sync,
} = useService();
const feed = ref<HTMLElement>();
const ending = ref<Serving>();
const recipient = ref<string>();
const offlineLease = ref<number>();
const modalOpen = computed(
  () =>
    ending.value !== undefined ||
    choices.value !== undefined ||
    offlineLease.value !== undefined,
);
const count = computed(() => [...draft.value].length);
const canReply = computed(
  () =>
    current.value &&
    !modalOpen.value &&
    !blocked.value &&
    !isPending('message', current.value) &&
    !loading.value &&
    draft.value.trim().length > 0 &&
    count.value <= 2000 &&
    !draft.value.includes('\0'),
);
watch(
  () => items.value.at(-1)?.seq,
  async () => {
    await nextTick();
    if (feed.value) feed.value.scrollTop = feed.value.scrollHeight;
  },
);
watch(current, () => {
  ending.value = undefined;
});
watch([choices, current], () => {
  recipient.value = undefined;
});
function send() {
  if (canReply.value && current.value) void act('message', current.value);
}
function cancelTransfer() {
  choices.value = undefined;
  recipient.value = undefined;
}
function handoff() {
  const targetAgentId = recipient.value;
  if (
    !current.value ||
    !choices.value?.some((a) => a.agentId === targetAgentId) ||
    targetAgentId === undefined
  )
    return;
  cancelTransfer();
  void act({ targetAgentId }, current.value);
}
function confirmOffline() {
  const version = offlineLease.value;
  offlineLease.value = undefined;
  if (version !== undefined) void shift('offline', version);
}
function finish() {
  const row = ending.value;
  ending.value = undefined;
  if (row === current.value && row) void act('end', row);
}
function time(value: string) {
  return new Date(value).toLocaleString(undefined, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}
function line(item: Extract<Item, { kind: 'system' }>) {
  const when = time(item.createdAt);
  if (item.eventType === 'end' && item.fromName === null)
    return $t('page.im.service.closed', { when });
  return $t(`page.im.service.${item.eventType}`, {
    when,
    round: item.roundNo,
    from: item.fromName,
    to: item.toName,
  });
}
function memberName(nickname: null | string) {
  // 会员未设置昵称或已注销时，昵称为 null。
  return nickname === null ? $t('page.im.service.noNickname') : nickname;
}
const duplicateNames = computed(() => {
  const seen = new Set<string>();
  const duplicates = new Set<string>();
  if (board.value) {
    for (const { memberNickname } of board.value.serving.items) {
      if (memberNickname === null) continue;
      if (seen.has(memberNickname)) duplicates.add(memberNickname);
      seen.add(memberNickname);
    }
  }
  return duplicates;
});
function servingName({ memberNickname, queueNo }: Serving) {
  if (memberNickname !== null && !duplicateNames.value.has(memberNickname))
    return memberNickname;
  return `${memberName(memberNickname)} · ${$t('page.im.service.queue', { number: queueNo })}`;
}
function minutes(value: string) {
  return Math.max(0, Math.floor((Date.now() - Date.parse(value)) / 60_000));
}
</script>
<template>
  <Page auto-content-height>
    <ElEmpty v-if="!allowed" :description="$t('page.im.service.denied')" />
    <section
      :inert="modalOpen"
      v-else
      class="bg-card flex h-full min-h-0 flex-col overflow-hidden rounded-lg border"
    >
      <header class="flex flex-wrap items-center gap-3 border-b px-5 py-4">
        <h1 class="mr-2 text-base font-medium">
          {{ $t('page.im.service.title') }}
        </h1>
        <ElTag v-if="connectionTag" :type="connectionTag.type" effect="plain">
          {{ connectionTag.label }}
        </ElTag>
        <template v-if="board">
          <div class="text-muted-foreground text-sm">
            {{ $t('page.im.config.mode') }} ·
            {{ $t(`page.im.config.${board.assignmentMode}`) }}
          </div>
          <div class="text-muted-foreground text-sm">
            {{ $t('page.im.service.serving') }}
            <span class="text-foreground font-medium tabular-nums">
              {{ board.activeCount }} / {{ board.maxConcurrentPerAgent }}
            </span>
          </div>
        </template>
        <div class="ml-auto">
          <ElButton :disabled="busy || modalOpen" @click="refresh">
            {{ $t('page.im.service.refresh') }}
          </ElButton>
          <ElButton
            v-if="board?.accepting"
            :disabled="modalOpen || blocked"
            @click="offlineLease = board.leaseVersion"
          >
            {{ $t('page.im.service.offline') }}
          </ElButton>
          <ElButton
            v-else
            type="primary"
            :disabled="modalOpen || blocked"
            @click="board && shift('online', board.leaseVersion)"
          >
            {{ $t('page.im.service.online') }}
          </ElButton>
        </div>
      </header>
      <div
        v-if="notice || pending.size > 0"
        role="status"
        class="bg-muted border-b px-5 py-2 text-sm"
      >
        {{ notice }}
        <div v-if="pending.size > 0">
          {{ $t('page.im.service.unknown', { count: pending.size }) }}
        </div>
        <ElButton
          v-if="pending.size > 0"
          link
          type="primary"
          :disabled="busy || modalOpen"
          @click="check"
        >
          {{ $t('page.im.service.verify') }}
        </ElButton>
      </div>
      <div
        class="grid min-h-0 flex-1 grid-cols-[minmax(min(164px,42%),30%)_minmax(0,1fr)]"
      >
        <aside class="overflow-y-auto border-r p-3">
          <template v-if="board?.accepting">
            <h2 class="px-2 py-3 font-medium">
              {{ $t('page.im.service.waiting') }} · {{ board.waiting.total }}
            </h2>
            <p
              v-if="!board.waiting.total"
              class="text-muted-foreground px-2 py-4 text-sm"
            >
              {{ $t('page.im.service.empty') }}
            </p>
            <div
              v-for="(row, index) in board.waiting.items"
              :key="row.conversationId"
              class="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-md border p-3"
            >
              <div class="min-w-0 wrap-anywhere">
                <span class="font-medium">
                  {{ memberName(row.memberNickname) }}
                </span>
                <p class="text-muted-foreground mt-1 text-xs">
                  {{ $t('page.im.service.queue', { number: row.queueNo }) }} ·
                  {{
                    $t('page.im.service.minutes', {
                      time: minutes(row.queuedAt),
                    })
                  }}
                </p>
              </div>
              <ElButton
                v-if="
                  index === 0 && page === 1 && board.assignmentMode === 'claim'
                "
                type="primary"
                :disabled="
                  modalOpen ||
                  blocked ||
                  isPending('claim', row) ||
                  board.activeCount >= board.maxConcurrentPerAgent
                "
                @click="act('claim', row)"
              >
                {{ $t('page.im.service.take') }}
              </ElButton>
            </div>
            <ElPagination
              v-if="board.waiting.total > 100"
              v-model:current-page="page"
              small
              :total="board.waiting.total"
              :page-size="100"
              layout="prev, pager, next"
              @current-change="refresh()"
            />
            <h2 class="mt-4 border-t px-2 py-4 font-medium">
              {{ $t('page.im.service.serving') }} · {{ board.serving.total }}
            </h2>
            <ElButton
              v-for="row in board.serving.items"
              :key="row.conversationId"
              text
              :disabled="modalOpen || blocked"
              :bg="row.conversationId === current?.conversationId"
              :aria-pressed="row.conversationId === current?.conversationId"
              :type="
                row.conversationId === current?.conversationId
                  ? 'primary'
                  : 'default'
              "
              class="mb-1 ml-0! h-auto! w-full justify-start! text-left! whitespace-normal! wrap-anywhere"
              @click="select(row)"
            >
              <span>
                {{ servingName(row) }}
                <span
                  class="text-muted-foreground mt-1 flex flex-wrap items-center gap-2 text-xs"
                >
                  {{ $t('page.im.service.round', { round: row.roundNo }) }}
                  <ElTag
                    v-if="row.startKind !== 'claim'"
                    size="small"
                    effect="plain"
                  >
                    {{
                      row.startKind === 'auto'
                        ? $t('page.im.config.auto')
                        : $t('page.im.service.received')
                    }}
                  </ElTag>
                </span>
              </span>
            </ElButton>
            <p
              v-if="!board.serving.total"
              class="text-muted-foreground px-2 py-3 text-sm"
            >
              {{ $t('page.im.service.noActive') }}
            </p>
          </template>
          <p v-else class="text-muted-foreground p-4 text-sm">
            {{ $t('page.im.service.start') }}
          </p>
        </aside>
        <main class="flex min-h-0 min-w-0 flex-col">
          <ElEmpty
            v-if="!current"
            class="m-auto"
            :description="$t('page.im.service.private')"
          />
          <template v-else>
            <div
              class="flex flex-wrap items-center justify-between gap-2 border-b px-5 py-3"
            >
              <h2 class="font-medium wrap-anywhere">
                {{ servingName(current) }} ·
                {{ $t('page.im.service.round', { round: current.roundNo }) }}
              </h2>
              <div>
                <ElButton
                  :disabled="
                    modalOpen || blocked || isPending('transfer', current)
                  "
                  :loading="choosing"
                  @click="loadAgents"
                >
                  {{ $t('page.im.service.handoff') }}
                </ElButton>
                <ElButton
                  :disabled="modalOpen || blocked || isPending('end', current)"
                  @click="ending = current"
                >
                  {{ $t('page.im.service.finish') }}
                </ElButton>
              </div>
            </div>
            <div
              ref="feed"
              class="bg-muted/40 min-h-0 flex-1 overflow-y-auto px-5 py-3"
            >
              <div v-if="first && first.seq !== '1'" class="text-center">
                <ElButton
                  link
                  type="primary"
                  :loading="loading"
                  @click="sync(true)"
                >
                  {{ $t('page.im.earlier') }}
                </ElButton>
              </div>
              <template v-for="item in items" :key="item.seq">
                <div
                  v-if="item.kind === 'system'"
                  class="text-muted-foreground my-4 flex items-center gap-4 text-center text-xs"
                >
                  <span class="grow border-t"></span>{{ line(item)
                  }}<span class="grow border-t"></span>
                </div>
                <div
                  v-else
                  class="mb-4 flex flex-col gap-1"
                  :class="
                    item.senderDomain === 'admin' ? 'items-end' : 'items-start'
                  "
                >
                  <p class="text-muted-foreground text-xs">
                    {{
                      item.senderDomain === 'admin'
                        ? item.senderName
                        : $t('page.im.service.member')
                    }}
                    · {{ time(item.createdAt) }}
                  </p>
                  <p
                    class="max-w-[80%] rounded-lg px-4 py-3 whitespace-pre-wrap break-all"
                    :class="
                      item.senderDomain === 'admin'
                        ? 'bg-primary text-primary-foreground'
                        : 'bg-card border'
                    "
                  >
                    {{ item.text }}
                  </p>
                </div>
              </template>
            </div>
            <footer class="border-t p-4">
              <ElInput
                v-model="draft"
                type="textarea"
                :rows="3"
                :disabled="
                  modalOpen || blocked || isPending('message', current)
                "
                resize="none"
                :placeholder="$t('page.im.placeholder')"
                @keydown.ctrl.enter.prevent="send"
              />
              <div class="mt-2 flex items-center justify-end gap-3">
                <div class="text-muted-foreground text-xs">
                  {{ count }} / 2000
                </div>
                <ElButton type="primary" :disabled="!canReply" @click="send">
                  {{ $t('page.im.service.reply') }}
                </ElButton>
              </div>
            </footer>
          </template>
        </main>
      </div>
    </section>
    <OfflineModal
      v-if="offlineLease !== undefined"
      :active-count="board?.activeCount"
      :disabled="blocked || !board?.accepting"
      @cancel="offlineLease = undefined"
      @confirm="confirmOffline"
    />
    <TransferModal
      v-if="choices"
      v-model:recipient="recipient"
      :choices="choices"
      :blocked="blocked"
      @cancel="cancelTransfer"
      @confirm="handoff"
    />
    <EndModal
      v-if="ending"
      :blocked="blocked"
      @cancel="ending = undefined"
      @confirm="finish"
    />
  </Page>
</template>
