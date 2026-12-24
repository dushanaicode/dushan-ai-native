import type { Receipt } from './index';

import type { NativeRequestConfig } from '#/api/response';

import { z } from '@vben/common-ui';

import { requestClient } from '#/api/request';

export interface SessionRow {
  conversationId: string;
  memberNickname: null | string;
  queueNo: string;
  roundNo: number;
  version: number;
}
export interface Waiting extends SessionRow {
  state: 'waiting';
  queuedAt: string;
}
export interface Serving extends SessionRow {
  state: 'serving';
  startKind: 'auto' | 'claim' | 'transfer';
  lastSeq: string;
}
export interface Shift {
  accepting: boolean;
  activeCount: number;
  assignmentMode: 'auto' | 'claim';
  leaseUntil: null | string;
  leaseVersion: number;
  maxConcurrentPerAgent: number;
}
export interface Workbench extends Shift {
  waiting: { items: Waiting[]; total: number };
  serving: { items: Serving[]; total: number };
}

export const serviceId = z
  .string()
  .refine(
    (v) => /^[1-9]\d{0,18}$/.test(v) && BigInt(v) <= 9_223_372_036_854_775_807n,
  );
const name = z.string().regex(/\S/).nullable();
const entry = z.object({
  createdAt: z.string(),
  id: serviceId,
  seq: serviceId,
});
const item = z
  .discriminatedUnion('kind', [
    entry.extend({
      kind: z.literal('text'),
      senderDomain: z.enum(['admin', 'member']),
      senderName: name,
      text: z.string(),
    }),
    entry.extend({
      kind: z.literal('system'),
      eventType: z.enum([
        'auto',
        'claim',
        'end',
        'enter',
        'reenter',
        'requeue',
        'transfer',
      ]),
      fromName: name,
      roundNo: z.number().int().positive(),
      toName: name,
    }),
  ])
  .refine((row) => {
    if (row.kind === 'text')
      return row.senderDomain === 'member' || row.senderName !== null;
    if (row.eventType === 'transfer')
      return row.fromName !== null && row.toName !== null;
    if (row.eventType === 'auto' || row.eventType === 'claim')
      return row.toName !== null;
    return true;
  });
const history = z.object({
  version: z.number().int().positive(),
  lastSeq: serviceId,
  items: z.array(item),
});

export type Item = z.infer<typeof item>;
export type ServiceHistory = z.infer<typeof history>;
export interface Operation {
  requestId: string;
  conversationId: string;
  expectedVersion: number;
  leaseVersion: number;
}
export interface Agent {
  agentId: string;
  name: string;
  remaining: number;
}
interface Action {
  action: 'claim' | 'end' | 'transfer';
  requestId: string;
  conversationId: string;
  version: number;
}

const root = '/im/service/';
export function workbench(page: number, config: NativeRequestConfig) {
  return requestClient.get<Workbench>(`${root}workbench`, {
    ...config,
    params: { page, pageSize: 100 },
  });
}
export function duty(
  action: 'heartbeat' | 'offline' | 'online',
  leaseVersion: number,
  config: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<Shift>(root + action, { leaseVersion }, options);
}
export function agents(config: NativeRequestConfig) {
  return requestClient.get<Agent[]>(`${root}agents`, config);
}
export function transition(
  action: Action['action'],
  body: Operation,
  config: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<Action>(root + action, body, options);
}
export function reply(
  body: Operation & { text: string },
  config: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<Receipt>(`${root}message/send`, body, options);
}
export function serviceResult(
  message: boolean,
  requestId: string,
  config: NativeRequestConfig,
) {
  return requestClient.get<Action | null | Receipt>(
    root + (message ? 'message/send-result' : 'action-result'),
    { ...config, params: { requestId } },
  );
}
export async function serviceHistory(
  conversationId: string,
  cursor: { afterSeq?: string; beforeSeq?: string },
  config: NativeRequestConfig,
) {
  const data = await requestClient.get<unknown>(`${root}message/list`, {
    ...config,
    params: { conversationId, ...cursor, limit: 50 },
  });
  return history.parse(data);
}
