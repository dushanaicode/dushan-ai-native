<script lang="ts" setup>
import type { AiChatApi } from '#/api/ai/chat';

import {
  computed,
  defineAsyncComponent,
  defineComponent,
  h,
  onMounted,
  onScopeDispose,
  provide,
  ref,
  shallowRef,
  watch,
} from 'vue';
import { useRouter } from 'vue-router';

import { useAccess } from '@vben/access';
import {
  AuthenticationLoginExpiredModal,
  useVbenDrawer,
} from '@vben/common-ui';
import { useWatermark } from '@vben/hooks';
import { BookOpenText, CircleHelp, SvgGithubIcon } from '@vben/icons';
import { BasicLayout, LockScreen, UserDropdown } from '@vben/layouts';
import { preferences, usePreferences } from '@vben/preferences';
import { useAccessStore, useTabbarStore, useUserStore } from '@vben/stores';
import { openWindow, traverseTreeValues } from '@vben/utils';

import { ElMessage } from 'element-plus';

import { getPermissionInfoApi } from '#/api/core/auth';
import { isQrLoginEnabled } from '#/api/core/qr-login';
import { notifyError } from '#/api/error-feedback';
import { $t } from '#/locales';
import {
  buildDocUrl,
  projectLinks,
  useDocLinkConfig,
} from '#/services/doc-links';
import { isMobileWeb } from '#/services/qr-login';
import { getSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store';
import LoginForm from '#/views/_core/authentication/login.vue';

import NotificationCenter from '../components/notification-center.vue';
import ReadonlyDemoBadge from '../components/readonly-demo-badge.vue';
import { useRealtime } from '../services/realtime';

const ChatPanel = defineAsyncComponent(
  () => import('#/views/ai/chat/modules/chat-panel.vue'),
);
type Conversation = Pick<
  AiChatApi.Conversation,
  'id' | 'modelId' | 'modelName'
>;
const { hasAccessByCodes } = useAccess();
// Keep the drawer and its last conversation scoped to the signed-in layout.
const ChatWorkspace = defineComponent((_, { expose }) => {
  const panel = ref<InstanceType<typeof ChatPanel>>();
  const conversation = shallowRef<Conversation | null>(null);
  type Question = { accepted: () => void; text: string };
  let question: Question | undefined;
  const [Drawer, drawer] = useVbenDrawer({
    footer: false,
    onBeforeClose: () => !panel.value?.deciding,
    onOpenChange(open) {
      if (!open) {
        question = undefined;
        panel.value?.clear();
      }
    },
  });
  // 首次打开时面板尚未挂载，由 ready 接手本次提问。
  function showPanel() {
    if (!panel.value) return;
    const pending = question;
    question = undefined;
    if (pending) void panel.value.ask(pending.text, pending.accepted);
    else void panel.value.open(conversation.value);
  }
  function open(row?: Conversation | null, pending?: Question) {
    if (panel.value?.deciding) return;
    question = pending;
    if (row !== undefined) conversation.value = row;
    drawer.open();
    showPanel();
  }
  function ask(text: string, accepted: () => void) {
    open(null, { text, accepted });
  }
  function forget(id: string) {
    if (conversation.value?.id === id) {
      conversation.value = null;
      void drawer.close();
    }
  }
  expose({ ask, open, forget });
  return () =>
    h(
      Drawer,
      {
        title: $t('ai.group'),
        class: 'w-full! sm:w-[520px]!',
        contentClass: 'p-0! overflow-hidden',
      },
      {
        default: () =>
          h(ChatPanel, {
            ref: panel,
            onReady: showPanel,
            onSelect: (row: Conversation | null) => {
              conversation.value = row;
            },
            onExpired: () => {
              conversation.value = null;
              void drawer.close();
            },
          }),
      },
    );
});
const workspace = ref<{
  ask: (text: string, accepted: () => void) => void;
  forget: (id: string) => void;
  open: (row?: Conversation | null) => void;
}>();
provide('aiChatPanel', workspace);

const realtime = useRealtime();

const router = useRouter();
const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const tabbarStore = useTabbarStore();
const { destroyWatermark, updateWatermark } = useWatermark();
const { isDark } = usePreferences();
const qrLoginState = ref<'disabled' | 'enabled' | 'error' | 'idle'>('idle');
const qrLoginLoading = ref(false);

async function loadQrLoginAvailability() {
  if (!isMobileWeb()) {
    qrLoginState.value = 'disabled';
    return;
  }
  if (qrLoginLoading.value) {
    return;
  }
  qrLoginLoading.value = true;
  try {
    const enabled = await isQrLoginEnabled();
    qrLoginState.value = enabled ? 'enabled' : 'disabled';
  } catch {
    qrLoginState.value = 'error';
    ElMessage.error($t('qrLogin.statusLoadFailed'));
  } finally {
    qrLoginLoading.value = false;
  }
}

onMounted(() => {
  void loadQrLoginAvailability();
});

const { docSite, deepDiveSite } = useDocLinkConfig();

function openLink(url: string) {
  openWindow(url, { target: '_blank' });
}

const menus = computed(() => [
  ...(qrLoginState.value === 'enabled'
    ? [
        {
          handler: () => router.push({ name: 'QrLoginScan' }),
          icon: 'lucide:scan-line',
          text: $t('qrLogin.scan'),
        },
      ]
    : []),
  ...(qrLoginState.value === 'error'
    ? [
        {
          handler: () => {
            void loadQrLoginAvailability();
          },
          icon: 'lucide:refresh-cw',
          text: $t('qrLogin.retryScanCheck'),
        },
      ]
    : []),
  {
    handler: () => {
      router.push({ name: 'Profile' });
    },
    icon: 'lucide:user',
    text: $t('page.auth.profile'),
  },
  ...(docSite
    ? [
        {
          handler: () =>
            openLink(
              buildDocUrl(docSite, '', {
                channel: 'help_menu',
                content: 'home',
              }),
            ),
          icon: BookOpenText,
          text: $t('utils.docLinks.docs'),
        },
      ]
    : []),
  ...(deepDiveSite
    ? [
        {
          handler: () =>
            openLink(
              buildDocUrl(deepDiveSite, '', {
                channel: 'help_menu',
                content: 'home',
              }),
            ),
          icon: 'lucide:graduation-cap',
          text: $t('utils.docLinks.deepDive'),
        },
      ]
    : []),
  {
    handler: () => openLink(projectLinks.github),
    icon: SvgGithubIcon,
    text: 'GitHub',
  },
  {
    handler: () => openLink(projectLinks.mirror),
    icon: 'simple-icons:gitee',
    text: 'Gitee',
  },
  {
    handler: () => openLink(projectLinks.issues),
    icon: CircleHelp,
    text: $t('utils.docLinks.feedback'),
  },
]);

const avatar = computed(() => {
  return userStore.userInfo?.avatar || preferences.app.defaultAvatar;
});

// 两个页头确认框和通知列表随已登录身份重建，旧确认回调只持有打开时的代次。
const session = getSession();
const owner = shallowRef(session.capture());
let active = true;
const stop = session.subscribe((next, previous) => {
  if (next.token !== null && next.generation !== previous.generation) {
    owner.value = next;
  }
});
onScopeDispose(() => {
  active = false;
  stop();
});
// 切换语言只更新已授权路由的名称，不重建路由或覆盖本次登录的权限。
watch(
  () => preferences.app.locale,
  async (_, __, onCleanup) => {
    const expected = session.capture();
    if (expected.token === null) return;
    let cancelled = false;
    onCleanup(() => {
      cancelled = true;
    });
    const current = () =>
      !cancelled && session.capture().generation === expected.generation;
    try {
      const { menus, user } = await getPermissionInfoApi();
      if (!current()) return;
      if (user.userId !== expected.userId) {
        throw new Error($t('page.auth.menuLoadFailed'));
      }
      const titles = new Map<string, string>(
        traverseTreeValues(
          menus,
          (node) => [`menu-${node.id}`, node.title] as const,
        ),
      );
      for (const route of router.getRoutes()) {
        const title = titles.get(String(route.name));
        if (title === undefined) continue;
        route.meta.title = title;
        const menu = accessStore.getMenuByPath(route.path);
        if (menu) menu.name = title;
      }
      for (const tab of tabbarStore.tabs) {
        const title = titles.get(String(tab.name));
        if (title !== undefined) tab.meta.title = title;
      }
      tabbarStore.setUpdateTime();
      const { name, path, query, hash } = router.currentRoute.value;
      // 关联子页也显示来自后端的上级面包屑。
      if (typeof name === 'string' && name.startsWith('menu-')) {
        await router.replace({ path, query, hash, force: true });
      }
    } catch (error) {
      if (current()) notifyError(error, $t('page.auth.menuLoadFailed'));
    }
  },
);

const handleLogout = computed(() => {
  const expected = owner.value;
  return async () => {
    if (!active || session.capture().generation !== expected.generation) return;
    try {
      await authStore.logout(false, expected);
    } catch (error) {
      notifyError(error, $t('authentication.signOutUnconfirmed'));
    }
  };
});

watch(
  () => ({
    content: preferences.app.watermarkContent,
    enable: preferences.app.watermark,
    isDark: isDark.value,
    userInfo: userStore.userInfo,
  }),
  async ({ content, enable, isDark: isDarkValue, userInfo }) => {
    if (!enable) {
      destroyWatermark();
      return;
    }

    let watermarkText = content;
    if (!watermarkText) {
      if (!userInfo) {
        return;
      }
      if (
        typeof userInfo.username !== 'string' ||
        userInfo.username.trim().length === 0
      ) {
        destroyWatermark();
        throw new Error('用户资料不完整：缺少必需的用户名，无法生成水印');
      }
      const realName =
        typeof userInfo.realName === 'string' &&
        userInfo.realName.trim().length > 0
          ? userInfo.realName.trim()
          : '';
      watermarkText = realName
        ? `${userInfo.username.trim()} - ${realName}`
        : userInfo.username.trim();
    }

    const watermarkColor = isDarkValue
      ? 'rgba(255, 255, 255, 0.12)'
      : 'rgba(0, 0, 0, 0.12)';

    await updateWatermark({
      advancedStyle: {
        colorStops: [
          {
            color: watermarkColor,
            offset: 0,
          },
          {
            color: watermarkColor,
            offset: 1,
          },
        ],
        type: 'linear',
      },
      content: watermarkText,
    });
  },
  {
    immediate: true,
  },
);
</script>

<template>
  <BasicLayout
    :key="owner.generation"
    :avatar
    :text="userStore.userInfo?.realName"
    @clear-preferences-and-logout="handleLogout"
    @logout="handleLogout"
  >
    <template #header-right-0>
      <ReadonlyDemoBadge />
      <button
        v-if="hasAccessByCodes(['ai:chat:query'])"
        type="button"
        class="text-primary hover:bg-accent mx-1 inline-flex h-8 items-center gap-1 rounded-md px-2 text-sm font-medium"
        :aria-label="$t('ai.group')"
        @click="workspace?.open()"
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path
            d="M20 14a4 4 0 0 1-4 4H9l-5 4V7a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4zM8 9h8M8 13h5"
          />
        </svg>
        <span class="hidden sm:inline">{{ $t('ai.group') }}</span>
      </button>
    </template>
    <template #user-dropdown>
      <UserDropdown
        :avatar
        :menus
        :text="userStore.userInfo?.realName"
        @clear-preferences-and-logout="handleLogout"
        @logout="handleLogout"
      />
    </template>
    <template #notification>
      <NotificationCenter v-if="realtime" :runtime="realtime.notifications" />
    </template>
    <template #extra>
      <ChatWorkspace
        v-if="hasAccessByCodes(['ai:chat:query'])"
        ref="workspace"
      />
      <AuthenticationLoginExpiredModal
        v-model:open="accessStore.loginExpired"
        :avatar
      >
        <LoginForm />
      </AuthenticationLoginExpiredModal>
    </template>
    <template #lock-screen>
      <LockScreen :avatar @to-login="handleLogout" />
    </template>
  </BasicLayout>
</template>
