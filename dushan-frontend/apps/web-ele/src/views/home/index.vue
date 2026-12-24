<script lang="ts" setup>
import type { Ref } from 'vue';

import {
  computed,
  inject,
  onActivated,
  onDeactivated,
  onScopeDispose,
  ref,
  shallowReactive,
  toRef,
  unref,
  watch,
} from 'vue';
import { useRouter } from 'vue-router';

import { useAccess } from '@vben/access';
import { Page, VbenAvatar } from '@vben/common-ui';
import {
  ArrowRightLeft,
  ArrowUp,
  ChevronRight,
  Inbox,
  MailCheck,
  RotateCw,
  SquareCheckBig,
  UserRoundPen,
} from '@vben/icons';
import { preferences } from '@vben/preferences';
import { useUserStore } from '@vben/stores';

import {
  ElButton,
  ElCard,
  ElInput,
  ElSkeleton,
  ElSkeletonItem,
  ElStatistic,
} from 'element-plus';

import { getTodoPage } from '#/api/bpm';
import { getCustomerPage } from '#/api/crm/customer';
import { getUnreadNoticeMessageCount } from '#/api/system/notification/notice-message';
import { getOrderPage, getRefundPage } from '#/api/trade';
import { $t } from '#/locales';
import { useRealtime } from '#/services/realtime';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import { ledger } from '#/views/bpm/operation';

defineOptions({ name: 'Home' });

const user = useUserStore();
const router = useRouter();
const { hasAccessByCodes } = useAccess();
const operation = useSessionOperation();
const signedIn = ref(operation.isCurrent());
const active = ref(true);
const now = ref(new Date());
const greeting = computed(() => {
  const hour = now.value.getHours();
  if (hour < 5 || hour >= 18) return 'page.home.evening';
  if (hour < 11) return 'page.home.morning';
  if (hour < 13) return 'page.home.noon';
  return 'page.home.afternoon';
});

const canAsk = computed(
  () =>
    hasAccessByCodes(['ai:chat:query']) && hasAccessByCodes(['ai:chat:send']),
);
const panel = inject<
  Ref<
    | undefined
    | {
        ask: (text: string, accepted: () => void) => void;
      }
  >
>('aiChatPanel')!;
const question = ref('');
const examples = computed(() =>
  [
    { codes: ledger, label: 'ai.home.receivables' },
    { codes: [...ledger, 'bpm:task:todo'], label: 'ai.home.approvals' },
    { codes: ['member:user:query'], label: 'ai.home.members' },
    { codes: ['system:user:query'], label: 'ai.home.staff' },
  ]
    .filter(({ codes }) => codes.every((code) => hasAccessByCodes([code])))
    .map(({ label }) => ({ code: label, label })),
);

function ask(text: string) {
  if (!operation.isCurrent() || !canAsk.value || !text.trim() || !panel.value)
    return;
  panel.value.ask(text.trim(), () => {
    if (operation.isCurrent() && question.value === text) question.value = '';
  });
}

function onEnter(event: Event) {
  if (!(event instanceof KeyboardEvent) || event.shiftKey || event.isComposing)
    return;
  event.preventDefault();
  ask(question.value);
}

const controller = new AbortController();
const config = { ...operation.config, signal: controller.signal };
const page = { page: 1, pageSize: 1 };
const notifications = useRealtime()?.notifications;
const orderFilter = { state: 'TO_FULFILL' } as const;
const refundFilter = { state: 'REQUESTED' } as const;
const customerFilter = { due: 'pending' } as const;
const tasks = [
  {
    key: 'orders',
    icon: Inbox,
    path: '/trade/order',
    query: orderFilter,
    codes: ['trade:order:query'],
    load: () =>
      getOrderPage({ ...page, ...orderFilter }, config).then(
        ({ total }) => total,
      ),
  },
  {
    key: 'refunds',
    icon: ArrowRightLeft,
    path: '/trade/refund',
    query: refundFilter,
    codes: ['trade:order:query', 'trade:refund:query'],
    load: () =>
      getRefundPage({ ...page, ...refundFilter }, config).then(
        ({ total }) => total,
      ),
  },
  {
    key: 'approvals',
    icon: SquareCheckBig,
    path: '/bpm/todo',
    query: { todo: 'all' },
    codes: [...ledger, 'bpm:task:todo'],
    load: () => getTodoPage(page, config).then(({ total }) => total),
  },
  {
    key: 'customers',
    icon: UserRoundPen,
    path: '/crm/customer',
    query: customerFilter,
    codes: ['crm:customer:query'],
    load: () =>
      getCustomerPage({ ...page, ...customerFilter }, config).then(
        ({ total }) => total,
      ),
  },
  {
    key: 'messages',
    icon: MailCheck,
    path: '/my-notice-message',
    query: { readStatus: 'false' },
    // 个人站内信只要求员工登录，无额外菜单权限。
    codes: [],
    load: () =>
      notifications
        ? notifications
            .refreshUnread()
            .then(() => toRef(notifications, 'unreadCount'))
        : getUnreadNoticeMessageCount(controller.signal),
  },
];
type Task = (typeof tasks)[number] & {
  count?: 'failed' | number | Ref<number>;
};
const cards = computed(() =>
  tasks
    .filter(({ codes }) => codes.every((code) => hasAccessByCodes([code])))
    .map((task) => shallowReactive<Task>({ ...task })),
);

async function load(task: Task) {
  const current = operation.bindTarget();
  delete task.count;
  try {
    const total = await task.load();
    if (current()) task.count = total;
  } catch {
    if (current()) task.count = 'failed';
  }
}

function select(task: Task) {
  if (!operation.isCurrent()) return;
  if (task.count === 'failed') return void load(task);
  const { path, query } = task;
  // 沿用普通菜单的页签键，避免另开一个带筛选参数的页签。
  void router.push(query ? { path, query: { ...query, pageKey: path } } : path);
}

watch(
  [cards, active],
  () => {
    operation.changeTarget();
    if (!active.value || !operation.isCurrent()) return;
    for (const task of cards.value) void load(task);
  },
  { immediate: true },
);

onActivated(() => {
  now.value = new Date();
  active.value = true;
});
onDeactivated(() => {
  active.value = false;
});
const unsubscribe = getSession().subscribe((next, previous) => {
  if (next.generation !== previous.generation) {
    signedIn.value = false;
    question.value = '';
    controller.abort();
  }
});
onScopeDispose(() => {
  unsubscribe();
  controller.abort();
});
</script>

<template>
  <Page
    v-if="signedIn"
    content-class="mx-auto w-full max-w-6xl space-y-6 sm:p-8"
  >
    <header v-if="user.userInfo" class="flex items-center gap-4 py-2">
      <VbenAvatar
        :src="
          user.userInfo.avatar === ''
            ? preferences.app.defaultAvatar
            : user.userInfo.avatar
        "
        :alt="user.userInfo.realName"
        class="size-14"
      />
      <div class="min-w-0">
        <h1 class="text-xl font-semibold wrap-anywhere">
          {{ $t(greeting, [user.userInfo.realName]) }}
        </h1>
        <p class="text-muted-foreground mt-1 text-sm">
          {{
            now.toLocaleDateString(preferences.app.locale, {
              dateStyle: 'full',
            })
          }}
        </p>
      </div>
    </header>

    <ElCard v-if="canAsk" shadow="never" body-class="space-y-4 sm:p-6!">
      <h2 class="text-2xl font-semibold">{{ $t('ai.home.title') }}</h2>
      <div
        class="border-input focus-within:border-primary flex items-end gap-2 rounded-lg border p-2"
      >
        <ElInput
          v-model="question"
          type="textarea"
          :autosize="{ minRows: 2, maxRows: 5 }"
          resize="none"
          :maxlength="4000"
          :placeholder="$t('ai.home.placeholder')"
          :aria-label="$t('ai.home.title')"
          class="min-w-0 flex-1 [&_textarea]:shadow-none! [&_textarea]:placeholder:text-muted-foreground!"
          @keydown.enter="onEnter"
        />
        <ElButton
          type="primary"
          :disabled="!question.trim()"
          :icon="ArrowUp"
          @click="ask(question)"
        >
          {{ $t('ai.send') }}
        </ElButton>
      </div>
      <div v-if="examples.length > 0" class="flex flex-wrap gap-2">
        <ElButton
          v-for="item in examples"
          :key="item.code"
          class="m-0! h-auto! max-w-full py-2! text-left whitespace-normal!"
          round
          @click="ask($t(item.label))"
        >
          {{ $t(item.label) }}
        </ElButton>
      </div>
    </ElCard>

    <section v-if="cards.length > 0" class="space-y-3">
      <h2 class="text-lg font-semibold">{{ $t('page.home.pending') }}</h2>
      <div
        class="grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5"
      >
        <ElCard
          v-for="task in cards"
          :key="task.key"
          shadow="hover"
          body-class="h-full p-0!"
        >
          <button
            class="hover:bg-accent/50 flex h-full w-full flex-col items-start justify-between gap-3 p-5 text-left"
            type="button"
            :disabled="task.count === undefined"
            @click="select(task)"
          >
            <span class="flex w-full items-center gap-2 text-sm">
              <component :is="task.icon" class="text-primary size-4 shrink-0" />
              {{ $t(`page.home.${task.key}`) }}
              <ChevronRight
                class="text-muted-foreground ml-auto size-4 shrink-0"
              />
            </span>
            <ElSkeleton v-if="task.count === undefined" animated>
              <template #template>
                <ElSkeletonItem class="h-8! w-16!" />
              </template>
            </ElSkeleton>
            <span
              v-else-if="task.count === 'failed'"
              class="text-destructive flex items-center gap-2 text-sm"
            >
              {{ $t('page.home.failed') }}
              <RotateCw class="size-4" :aria-label="$t('page.home.retry')" />
            </span>
            <ElStatistic
              v-else
              :value="unref(task.count)"
              class="max-w-full wrap-anywhere"
              :value-style="{ fontSize: '1.5rem', fontWeight: 600 }"
            />
          </button>
        </ElCard>
      </div>
    </section>
  </Page>
</template>
