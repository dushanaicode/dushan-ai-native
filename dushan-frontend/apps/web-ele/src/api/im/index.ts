import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export interface Conversation {
  conversationId: string;
  peerId: string;
  peerNickname: string;
  lastSeq: string;
}

export interface Message {
  messageId: string;
  seq: string;
  senderId: string;
  text: string;
  createTime: string;
}

export interface History {
  lastSeq: string;
  items: Message[];
}

export interface SendRequest {
  conversationId: string;
  requestId: string;
  text: string;
}

export interface Receipt {
  conversationId: string;
  requestId: string;
  messageId: string;
  seq: string;
  createTime: string;
}

export async function listConversations(
  page: number,
  config: NativeRequestConfig,
) {
  return parsePageResult<Conversation>(
    await requestClient.get('/im/conversation/page', {
      ...config,
      params: { page, pageSize: 20 },
    }),
  );
}

export function openDirect(peerId: string, config: NativeRequestConfig) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<Conversation>(
    '/im/conversation/open-direct',
    { peerId },
    options,
  );
}

export function history(
  conversationId: string,
  cursor: { afterSeq?: string; beforeSeq?: string },
  config: NativeRequestConfig,
) {
  return requestClient.get<History>('/im/message/list', {
    ...config,
    params: { conversationId, ...cursor, limit: 50 },
  });
}

export function sendMessage(request: SendRequest, config: NativeRequestConfig) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<Receipt>('/im/message/send', request, options);
}

export function sendResult(requestId: string, config: NativeRequestConfig) {
  return requestClient.get<null | Receipt>('/im/message/send-result', {
    ...config,
    params: { requestId },
  });
}
