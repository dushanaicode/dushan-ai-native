import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace AiChatApi {
  export interface Options {
    enabled: boolean;
    mode: 'read_only' | 'read_write';
    models: {
      id: string;
      name: string;
      providerName: string;
    }[];
  }

  export interface ConversationCreate {
    modelId: string;
    requestId: string;
  }

  export interface Conversation {
    id: string;
    modelId: string;
    modelName: string;
    title: null | string;
    updateTime: string;
  }

  export interface HistoryQuery extends Required<PageParam> {
    conversationId: string;
  }

  export interface TurnKey {
    conversationId: string;
    requestId: string;
  }

  export interface ChatSend extends TurnKey {
    text: string;
  }

  export interface ActionTarget {
    id: string;
    label: string;
    name: null | string;
  }

  export interface Proposal {
    caution: null | string;
    id: string;
    routeKey: string;
    summary: string;
    argumentHash: string;
    definitionHash: string;
    targets: ActionTarget[];
    targetCount: number;
    preview: {
      currentText: null | string;
      field: string;
      label: string;
      references: ActionTarget[];
      technical: boolean;
      unchanged: boolean;
      value: string;
      valueText: null | string;
    }[];
    expiresAt: string;
  }

  export interface Action extends Proposal {
    state:
      | 'executing'
      | 'expired'
      | 'failed'
      | 'not_executed'
      | 'pending'
      | 'rejected'
      | 'rolled_back'
      | 'succeeded'
      | 'unknown';
    outcome:
      | 'committed'
      | 'failed'
      | 'not_executed'
      | 'rolled_back'
      | 'unknown'
      | null;
    decision: 'approve' | 'reject' | null;
    errorCode: null | number;
    errorText: null | string;
    errorMessage: null | string;
    note: null | string;
    targetRequestId: null | string;
  }

  export interface Message {
    id: string;
    conversationId: string;
    requestId: string;
    role: 'assistant' | 'user';
    text: string;
    createTime: string;
    state:
      | 'cancelled'
      | 'completed'
      | 'failed'
      | 'running'
      | 'unknown'
      | 'waiting';
    actionId: null | string;
    errorCode: null | number;
    errorText: null | string;
  }

  export interface Turn {
    conversationId: string;
    requestId: string;
    state:
      | 'cancelled'
      | 'completed'
      | 'failed'
      | 'running'
      | 'unknown'
      | 'waiting';
    answer: string;
    errorCode: null | number;
    errorText: null | string;
    action: Action | null;
  }

  export interface Approve {
    id: string;
    argumentHash: string;
    decision: 'approve';
  }

  export interface Reject {
    id: string;
    argumentHash: string;
    decision: 'reject';
  }
}

export function getOptions(config?: NativeRequestConfig) {
  return requestClient.get<AiChatApi.Options>('/ai/chat/options', config);
}

export function createConversation(
  data: AiChatApi.ConversationCreate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<string>('/ai/chat/create', data, options);
}

export async function getConversationPage(
  params: Required<PageParam>,
  config?: NativeRequestConfig,
) {
  return parsePageResult<AiChatApi.Conversation>(
    await requestClient.get<PageResult<AiChatApi.Conversation>>(
      '/ai/chat/page',
      { ...config, params },
    ),
  );
}

export async function getMessagePage(
  params: AiChatApi.HistoryQuery,
  config?: NativeRequestConfig,
) {
  return parsePageResult<AiChatApi.Message>(
    await requestClient.get<PageResult<AiChatApi.Message>>(
      '/ai/chat/message-page',
      { ...config, params },
    ),
  );
}

export function getTurn(
  params: AiChatApi.TurnKey,
  config?: NativeRequestConfig,
) {
  return requestClient.get<AiChatApi.Turn>('/ai/chat/turn', {
    ...config,
    params,
  });
}

export function streamChat(
  data: AiChatApi.ChatSend,
  signal: AbortSignal,
  onMessage: (chunk: string) => void,
  config: NativeRequestConfig,
) {
  const options: NonNullable<Parameters<typeof requestClient.postSSE>[2]> & {
    allowAuthReplay: false;
  } = { allowAuthReplay: false, signal, requestConfig: config, onMessage };
  return requestClient.postSSE('/ai/chat/stream', data, options);
}

export function getAction(id: string, config?: NativeRequestConfig) {
  return requestClient.get<AiChatApi.Action>('/ai/chat/action', {
    ...config,
    params: { id },
  });
}

export function rejectAction(
  data: AiChatApi.Reject,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<AiChatApi.Action>('/ai/chat/reject', data, options);
}

export function approveAction(
  data: AiChatApi.Approve,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<AiChatApi.Action>(
    '/ai/chat/confirm',
    data,
    options,
  );
}

export function deleteConversation(id: string, config?: NativeRequestConfig) {
  const options: NativeRequestConfig = {
    ...config,
    params: { id },
    allowAuthReplay: false,
  };
  return requestClient.delete<true>('/ai/chat/delete', options);
}
