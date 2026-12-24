import type { SessionSnapshot } from '../session/coordinator';

import type { History, Message, Receipt, SendRequest } from '#/api/im';

export const imPendingKey = 'dushan:im:pending';

/** 启动时只核对临时交接的归属，正文仍由 IM 在恢复时校验。 */
export function ownsPendingMessages(value: string, session: SessionSnapshot) {
  if (session.userId === null || session.token === null) return false;
  try {
    const saved: unknown = JSON.parse(value);
    return (
      typeof saved === 'object' &&
      saved !== null &&
      'account' in saved &&
      saved.account === session.userId &&
      'generation' in saved &&
      saved.generation === session.generation
    );
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    return false;
  }
}

export interface MessageWindow {
  high: bigint;
  target: bigint;
  items: Message[];
  ids: Set<string>;
  loaded: boolean;
}

export function createWindow(): MessageWindow {
  return { high: 0n, target: 0n, items: [], ids: new Set(), loaded: false };
}

export function noteTarget(window: MessageWindow, seq: string) {
  const n = BigInt(seq);
  if (n > window.target) window.target = n;
}

/** 仅连续的 HTTP 记录可以推进水位，重复帧和回执只提示有新数据。 */
export function mergeHistory(
  window: MessageWindow,
  batch: History,
  earlier = false,
) {
  noteTarget(window, batch.lastSeq);
  const first = window.items[0];
  const fresh = batch.items.filter((item) => !window.ids.has(item.messageId));
  let high = window.high;
  if (earlier) {
    if (!first || fresh.length === 0) return false;
    high = BigInt(first.seq) - BigInt(fresh.length) - 1n;
  } else if (!window.loaded) {
    high = BigInt(batch.lastSeq) - BigInt(fresh.length);
    if (high < 0n || (fresh.length === 0 && high > 0n)) return false;
  }
  const ids = new Set<string>();
  for (const item of fresh) {
    if (
      BigInt(item.seq) !== high + 1n ||
      ids.has(item.messageId) ||
      BigInt(item.seq) > BigInt(batch.lastSeq)
    )
      return false;
    ids.add(item.messageId);
    high += 1n;
  }
  if (earlier) window.items.unshift(...fresh);
  else {
    if (window.loaded && fresh.length === 0 && high < window.target)
      return false;
    window.items.push(...fresh);
    window.high = high;
    window.loaded = true;
  }
  for (const id of ids) window.ids.add(id);
  return true;
}

export function matchesReceipt(
  request: SendRequest,
  receipt: Receipt,
  rows: Message[],
  account: string,
) {
  return (
    request.requestId === receipt.requestId &&
    request.conversationId === receipt.conversationId &&
    rows.some(
      (row) =>
        row.messageId === receipt.messageId &&
        row.seq === receipt.seq &&
        row.senderId === account &&
        row.text === request.text,
    )
  );
}
