import type { SocketConnection } from '#/services/websocket/connection';

import { computed, ref, watch } from 'vue';

import { useOnline } from '@vueuse/core';

import { $t } from '#/locales';

export function useConnectionTag(socket: SocketConnection | undefined) {
  const connected = computed(() => socket?.status === 'open');
  // 断网和切到后台都会回到 idle，只有恢复联网才开始新一轮连接。
  const online = useOnline();
  const wasOnline = ref(false);
  watch(
    [online, connected],
    ([available, open]) => {
      if (!available) wasOnline.value = false;
      else if (open) wasOnline.value = true;
    },
    { flush: 'sync' },
  );
  const connectionTag = computed(() => {
    if (!socket) return;
    if (!online.value)
      return { type: 'danger', label: $t('page.im.offline') } as const;
    if (connected.value)
      return { type: 'success', label: $t('page.im.online') } as const;
    if (
      !wasOnline.value &&
      socket.error === undefined &&
      ['connecting', 'idle', 'ticket'].includes(socket.status)
    )
      return { type: 'info', label: $t('page.im.connecting') } as const;
    return { type: 'danger', label: $t('page.im.disconnected') } as const;
  });
  return { connected, connectionTag };
}
