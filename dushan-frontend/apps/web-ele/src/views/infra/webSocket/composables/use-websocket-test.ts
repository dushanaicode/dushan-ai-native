import type { InfraWebSocketApi } from '#/api/infra/websocket';
import type { SystemUserApi } from '#/api/system/user';
import type { SocketMessage } from '#/services/websocket/protocol';

import {
  computed,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  onMounted,
  ref,
} from 'vue';

import { useAccess } from '@vben/access';
import { formatDate } from '@vben/utils';

import { ElMessage } from 'element-plus';

import { notifyError } from '#/api/error-feedback';
import {
  broadcastWebSocketMessage,
  getWebSocketStatus,
  sendWebSocketMessageToUser,
} from '#/api/infra/websocket';
import { getSimpleUserList } from '#/api/system/user';
import { $t } from '#/locales';
import { readRealtimeConfig } from '#/services/realtime';
import { getWebSocketTicket } from '#/services/realtime-ports';
import { SessionChangedError } from '#/services/session/coordinator';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import {
  buildSocketUrl,
  classifySocketClose,
  defaultSocketPolicy,
  SocketConnection,
} from '#/services/websocket/connection';
import { socketProtocol } from '#/services/websocket/protocol';
import { createRandomId } from '#/utils/random-id';

export const WEBSOCKET_QUERY_PERMISSION = 'infra:websocket:query';
export const WEBSOCKET_SEND_PERMISSION = 'infra:websocket:send';

/** SocketConnection 连接状态（小写） */
export type WebSocketConnectionStatus =
  | 'backoff'
  | 'closed'
  | 'connecting'
  | 'disposed'
  | 'exhausted'
  | 'idle'
  | 'open'
  | 'recovering'
  | 'ticket';

export type WebSocketTestContext = ReturnType<typeof useWebSocketTest>;

type LogType = 'error' | 'info' | 'received' | 'sent' | 'system';

export interface WebSocketTestLog {
  message: string;
  time: number;
  type: LogType;
}

export type WebSocketStatusLoadState =
  | 'error'
  | 'idle'
  | 'loaded'
  | 'loading'
  | 'unauthorized';

interface MessagePreset {
  labelKey: string;
  value: string;
  createMessage: () => InfraWebSocketApi.WebsocketMessageVO;
}

const DIRECT_MESSAGE_PRESETS: MessagePreset[] = [
  {
    createMessage: () => ({
      requestId: createRandomId(),
      type: 'ping',
    }),
    labelKey: 'infraTools.websocket.preset.ping',
    value: 'ping',
  },
  {
    createMessage: () => ({
      payload: {},
      type: 'get-user-info',
    }),
    labelKey: 'infraTools.websocket.preset.getUserInfo',
    value: 'get-user-info',
  },
  {
    createMessage: () => ({
      payload: {},
      type: 'get-app-config',
    }),
    labelKey: 'infraTools.websocket.preset.getAppConfig',
    value: 'get-app-config',
  },
];

function stringifyMessage(message: unknown) {
  return JSON.stringify(message, null, 2);
}

class LocalValidationError extends TypeError {}

function parseJsonMessage(
  content: string,
): InfraWebSocketApi.WebsocketMessageVO {
  let parsed: unknown;
  try {
    parsed = JSON.parse(content.trim()) as unknown;
  } catch (error) {
    if (error instanceof SyntaxError) {
      throw new LocalValidationError($t('page.infra.webSocket.invalidJson'));
    }
    throw error;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new LocalValidationError($t('page.infra.webSocket.objectRequired'));
  }
  if (typeof (parsed as { type?: unknown }).type !== 'string') {
    throw new LocalValidationError($t('page.infra.webSocket.typeRequired'));
  }
  return parsed as InfraWebSocketApi.WebsocketMessageVO;
}

function formatErrorReason(error: unknown, fallback: string) {
  if (error instanceof LocalValidationError) {
    return error.message;
  }
  return fallback;
}

const MAX_PROTOCOL_ERROR_CODE = 2_147_483_647;

function formatProtocolErrorMessage(payload: unknown): string {
  if (
    payload !== null &&
    typeof payload === 'object' &&
    !Array.isArray(payload)
  ) {
    const code = (payload as { code?: unknown }).code;
    if (
      typeof code === 'number' &&
      Number.isInteger(code) &&
      code >= 1 &&
      code <= MAX_PROTOCOL_ERROR_CODE
    ) {
      return $t('page.infra.webSocket.protocolCode', [code]);
    }
  }
  return $t('page.infra.webSocket.protocolError');
}

function assertWebSocketStatus(
  payload: unknown,
): asserts payload is InfraWebSocketApi.WebsocketStatusVO {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new LocalValidationError($t('page.infra.webSocket.invalidStatus'));
  }
  const record = payload as Record<string, unknown>;
  if (
    typeof record.enabled !== 'boolean' ||
    typeof record.path !== 'string' ||
    record.path.trim().length === 0 ||
    typeof record.sender_type !== 'string' ||
    record.sender_type.trim().length === 0 ||
    typeof record.login_required !== 'boolean' ||
    typeof record.active_connections !== 'number' ||
    !Number.isInteger(record.active_connections) ||
    record.active_connections < 0
  ) {
    throw new LocalValidationError($t('page.infra.webSocket.missingFields'));
  }
}

async function copyText(text: string) {
  if (
    typeof navigator === 'undefined' ||
    !navigator.clipboard ||
    typeof navigator.clipboard.writeText !== 'function'
  ) {
    throw new LocalValidationError($t('page.infra.webSocket.copyManually'));
  }
  await navigator.clipboard.writeText(text);
}

export function useWebSocketTest() {
  const operation = useSessionOperation();
  const { hasAccessByCodes } = useAccess();
  const config = readRealtimeConfig(
    {
      enabled: import.meta.env.VITE_WEBSOCKET_ENABLED,
      path: import.meta.env.VITE_WEBSOCKET_PATH,
    },
    window.location.origin,
  );
  const socket = config.enabled
    ? new SocketConnection({
        baseUrl: config.url,
        buildUrl: (base, ticket) => buildSocketUrl(base, ticket, 'infra'),
        getTicket: async (signal) => {
          if (!operation.isCurrent()) throw new SessionChangedError();
          return getWebSocketTicket('infra', signal);
        },
        classifyClose: classifySocketClose,
        protocol: socketProtocol,
        session: getSession(),
        policy: defaultSocketPolicy,
        onError: handleConnectionError,
      })
    : undefined;

  const canQuery = computed(() =>
    hasAccessByCodes([WEBSOCKET_QUERY_PERMISSION]),
  );
  const canSend = computed(() => hasAccessByCodes([WEBSOCKET_SEND_PERMISSION]));
  const initialPreset = DIRECT_MESSAGE_PRESETS[0];
  if (!initialPreset) {
    throw new Error('WebSocket 直连消息预设列表不能为空');
  }
  const directMessage = ref(stringifyMessage(initialPreset.createMessage()));
  const selectedPreset = ref(initialPreset.value);
  const defaultBroadcastMessage = {
    payload: {
      content: $t('page.infra.webSocket.maintenance'),
      event: 'new_announcement',
      title: $t('page.infra.webSocket.announcement'),
    },
    type: 'broadcast',
  };

  const defaultUserMessage = {
    payload: {
      content: $t('page.infra.webSocket.meeting'),
      title: $t('page.infra.webSocket.reminder'),
    },
    type: 'notice_message',
  };

  const broadcastMessage = ref(stringifyMessage(defaultBroadcastMessage));
  const targetUserMessage = ref(stringifyMessage(defaultUserMessage));
  const targetUserType = ref(2);
  const selectedUserId = ref<string>();
  const users = ref<SystemUserApi.UserSimpleRespVO[]>([]);
  const statusInfo = ref<InfraWebSocketApi.WebsocketStatusVO>();
  const statusLoadState = ref<WebSocketStatusLoadState>(
    canQuery.value ? 'idle' : 'unauthorized',
  );
  const statusLoadError = ref('');
  const statusLoading = ref(false);
  const userLoading = ref(false);
  const userLoadError = ref('');
  const sending = ref(false);
  const sentLogs = ref<WebSocketTestLog[]>([]);
  const receivedLogs = ref<WebSocketTestLog[]>([]);

  const wsStatus = computed(() => socket?.status ?? 'idle');
  const wsLastError = computed(() =>
    socket?.error === undefined
      ? undefined
      : $t('page.infra.webSocket.connectionFailed'),
  );
  const isConnected = computed(() => wsStatus.value === 'open');
  const canDisconnect = computed(() =>
    ['backoff', 'connecting', 'open', 'recovering', 'ticket'].includes(
      wsStatus.value,
    ),
  );
  const websocketEnabled = computed(() => Boolean(socket));
  const connectionUrl = computed(() =>
    config.enabled ? `${config.url.href}?audience=infra` : '',
  );

  function handleConnectionError() {
    if (operation.isCurrent())
      addLog('error', $t('page.infra.webSocket.connectionFailed'));
  }

  function ensureCanSend() {
    if (canSend.value) return true;
    ElMessage.warning($t('page.infra.webSocket.noSendPermission'));
    return false;
  }

  function showReceipt(receipt: InfraWebSocketApi.SocketReceipt) {
    if (receipt.accepted === 0) {
      ElMessage.warning(
        receipt.transport === 'local'
          ? $t('page.infra.webSocket.noConnections')
          : $t('page.infra.webSocket.noService'),
      );
      return;
    }
    ElMessage.success($t('page.infra.webSocket.submitted'));
  }

  function addLog(type: LogType, message: string) {
    const log: WebSocketTestLog = {
      message,
      time: Date.now(),
      type,
    };

    if (type === 'sent') {
      sentLogs.value.push(log);
      return;
    }
    if (type === 'received') {
      receivedLogs.value.push(log);
      return;
    }

    sentLogs.value.push(log);
    receivedLogs.value.push(log);
  }

  function ensureCanQuery() {
    if (!canQuery.value) {
      ElMessage.warning($t('page.infra.webSocket.noQueryPermission'));
      return false;
    }
    return true;
  }

  function ensureConnected() {
    if (!isConnected.value) {
      ElMessage.warning($t('page.infra.webSocket.notConnected'));
      return false;
    }
    return true;
  }

  function applyPreset(value = selectedPreset.value) {
    const preset = DIRECT_MESSAGE_PRESETS.find((item) => item.value === value);
    if (!preset) {
      return;
    }
    selectedPreset.value = value;
    directMessage.value = stringifyMessage(preset.createMessage());
  }

  async function refreshStatus() {
    if (!operation.isCurrent()) return;
    if (!canQuery.value) {
      statusInfo.value = undefined;
      statusLoadState.value = 'unauthorized';
      statusLoadError.value = '';
      ensureCanQuery();
      return;
    }

    statusLoading.value = true;
    statusLoadState.value = 'loading';
    statusLoadError.value = '';
    try {
      const nextStatus = await getWebSocketStatus();
      if (!operation.isCurrent()) return;
      assertWebSocketStatus(nextStatus);
      statusInfo.value = nextStatus;
      statusLoadState.value = 'loaded';
      addLog(
        'info',
        $t('page.infra.webSocket.statusRefreshed', [
          nextStatus.active_connections,
        ]),
      );
    } catch (error) {
      if (!operation.isCurrent()) return;
      statusInfo.value = undefined;
      statusLoadState.value = 'error';
      statusLoadError.value = formatErrorReason(
        error,
        $t('page.infra.webSocket.refreshFailed'),
      );
      addLog(
        'error',
        $t('page.infra.webSocket.refreshError', [statusLoadError.value]),
      );
      notifyError(error, $t('page.infra.webSocket.refreshFailed'));
    } finally {
      statusLoading.value = false;
    }
  }

  async function loadUsers() {
    if (!operation.isCurrent()) return;
    userLoading.value = true;
    userLoadError.value = '';
    try {
      const nextUsers = await getSimpleUserList();
      if (!operation.isCurrent()) return;
      users.value = nextUsers;
      if (
        selectedUserId.value !== undefined &&
        !nextUsers.some((item) => item.id === selectedUserId.value)
      ) {
        selectedUserId.value = undefined;
        ElMessage.warning($t('page.infra.webSocket.reselectUser'));
      }
      addLog(
        'info',
        $t('page.infra.webSocket.usersLoaded', [nextUsers.length]),
      );
    } catch (error) {
      if (!operation.isCurrent()) return;
      userLoadError.value = formatErrorReason(
        error,
        $t('page.infra.webSocket.userLoadFailed'),
      );
      addLog(
        'error',
        $t('page.infra.webSocket.userLoadError', [userLoadError.value]),
      );
    } finally {
      userLoading.value = false;
    }
  }

  function connectWebSocket() {
    if (!operation.isCurrent()) return;
    if (!socket) {
      ElMessage.warning($t('page.infra.webSocket.disabled'));
      return;
    }
    if (isConnected.value) {
      ElMessage.info($t('page.infra.webSocket.connected'));
      return;
    }

    void socket.connect().catch(handleConnectionError);
    addLog(
      'system',
      $t('page.infra.webSocket.connecting', [connectionUrl.value]),
    );
  }

  function disconnectWebSocket() {
    if (!socket) {
      return;
    }
    if (!canDisconnect.value) {
      ElMessage.info($t('page.infra.webSocket.disconnected'));
      return;
    }

    socket.disconnect();
    addLog('system', $t('page.infra.webSocket.disconnectRequested'));
  }

  function sendDirectMessage() {
    if (!operation.isCurrent() || !ensureConnected() || !socket) {
      return;
    }

    try {
      const message = parseJsonMessage(directMessage.value);
      socket.send(message);
      addLog(
        'sent',
        $t('page.infra.webSocket.directSent', [stringifyMessage(message)]),
      );
    } catch (error) {
      const reason = formatErrorReason(
        error,
        $t('page.infra.webSocket.unavailable'),
      );
      notifyError(error, reason);
      addLog('error', $t('page.infra.webSocket.directFailed', [reason]));
    }
  }

  async function sendBroadcast() {
    if (!operation.isCurrent() || !ensureCanSend()) {
      return;
    }

    sending.value = true;
    try {
      const message = parseJsonMessage(broadcastMessage.value);
      const receipt = await broadcastWebSocketMessage(
        { message },
        operation.config,
      );
      if (!operation.isCurrent()) return;
      addLog(
        'sent',
        $t('page.infra.webSocket.broadcastSent', [
          receipt.transport,
          receipt.accepted,
          stringifyMessage(message),
        ]),
      );
      showReceipt(receipt);
    } catch (error) {
      if (!operation.isCurrent()) return;
      addLog(
        'error',
        formatErrorReason(error, $t('page.infra.webSocket.broadcastFailed')),
      );
      notifyError(error, $t('page.infra.webSocket.broadcastFailed'));
    } finally {
      sending.value = false;
    }
  }

  async function sendToUser() {
    if (!operation.isCurrent() || !ensureCanSend()) {
      return;
    }
    if (!selectedUserId.value) {
      ElMessage.warning($t('infraTools.websocket.selectUserPlaceholder'));
      return;
    }

    sending.value = true;
    try {
      const message = parseJsonMessage(targetUserMessage.value);
      const userId = selectedUserId.value;
      const receipt = await sendWebSocketMessageToUser(
        {
          message,
          userId,
          userType: targetUserType.value,
        },
        operation.config,
      );
      if (!operation.isCurrent() || selectedUserId.value !== userId) return;
      addLog(
        'sent',
        $t('page.infra.webSocket.targetSent', [
          selectedUserId.value,
          receipt.transport,
          receipt.accepted,
          stringifyMessage(message),
        ]),
      );
      showReceipt(receipt);
    } catch (error) {
      if (!operation.isCurrent()) return;
      addLog(
        'error',
        formatErrorReason(error, $t('page.infra.webSocket.sendFailed')),
      );
      notifyError(error, $t('page.infra.webSocket.sendFailed'));
    } finally {
      sending.value = false;
    }
  }

  async function copyConnectionUrl() {
    try {
      await copyText(connectionUrl.value);
      ElMessage.success($t('page.infra.webSocket.copied'));
    } catch (error) {
      const message = formatErrorReason(
        error,
        $t('page.infra.webSocket.copyFailed'),
      );
      ElMessage.error(message);
      addLog('error', $t('page.infra.webSocket.copyError', [message]));
    }
  }

  function clearSentLogs() {
    sentLogs.value = [];
  }

  function clearReceivedLogs() {
    receivedLogs.value = [];
  }

  function formatLogTime(time: number) {
    return formatDate(time, 'YYYY-MM-DD HH:mm:ss.SSS');
  }

  function getLogTagType(type: LogType) {
    const tagTypeMap: Record<
      LogType,
      'danger' | 'info' | 'primary' | 'success' | 'warning'
    > = {
      error: 'danger',
      info: 'info',
      received: 'success',
      sent: 'warning',
      system: 'primary',
    };
    return tagTypeMap[type];
  }

  function getLogTypeText(type: LogType) {
    return $t(`infraTools.websocket.logType.${type}`);
  }

  function handleMessage(message: SocketMessage) {
    if (!operation.isCurrent()) return;
    if (message.type === 'connect') void refreshStatus();
    if (message.type === 'pong') {
      addLog(
        'received',
        $t('page.infra.webSocket.pong', [stringifyMessage(message)]),
      );
      return;
    }
    if (message.type === 'error') {
      addLog('error', formatProtocolErrorMessage(message.payload));
      return;
    }

    addLog(
      'received',
      $t('page.infra.webSocket.received', [stringifyMessage(message)]),
    );
  }

  let unsubscribe: (() => void) | undefined;
  function activateConnection() {
    if (socket && !isConnected.value && operation.isCurrent()) {
      void socket.connect().catch(handleConnectionError);
    }
  }

  onMounted(() => {
    if (socket) {
      unsubscribe = socket.on('*', handleMessage);
    }

    void loadUsers();
    activateConnection();
    if (canQuery.value) void refreshStatus();
  });

  onActivated(activateConnection);
  onDeactivated(() => socket?.disconnect());

  onBeforeUnmount(() => {
    unsubscribe?.();
    socket?.dispose();
  });

  return {
    applyPreset,
    broadcastMessage,
    canDisconnect,
    canQuery,
    canSend,
    clearReceivedLogs,
    clearSentLogs,
    connectWebSocket,
    connectionUrl,
    copyConnectionUrl,
    directMessage,
    disconnectWebSocket,
    formatLogTime,
    getLogTagType,
    getLogTypeText,
    isConnected,
    loadUsers,
    presets: DIRECT_MESSAGE_PRESETS,
    receivedLogs,
    refreshStatus,
    selectedPreset,
    selectedUserId,
    sendBroadcast,
    sendDirectMessage,
    sending,
    sendToUser,
    sentLogs,
    statusInfo,
    statusLoadError,
    statusLoadState,
    statusLoading,
    targetUserMessage,
    targetUserType,
    userLoadError,
    userLoading,
    users,
    websocketEnabled,
    websocketPath: computed(() =>
      statusInfo.value ? statusInfo.value.path : '',
    ),
    wsLastError,
    wsStatus,
  };
}
