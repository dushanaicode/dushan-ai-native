import type { AiChatApi } from '#/api/ai/chat';

import { z } from '@vben/common-ui';

const id = z.string().regex(/^[1-9]\d{0,18}$/);
const hash = z.string().regex(/^[a-f0-9]{64}$/);
const text = z.string().min(1);
const count = z.number().int().nonnegative();
const target = z
  .object({
    id: z.string().regex(/^\d{1,19}$/),
    label: text,
    name: text.nullable(),
  })
  .strict();
const proposal = z
  .object({
    id,
    routeKey: text,
    summary: z.string(),
    caution: text.nullable(),
    argumentHash: hash,
    definitionHash: hash,
    expiresAt: z
      .string()
      .regex(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$/)
      .refine((value) => Number.isFinite(Date.parse(value + 'Z'))),
    targets: z.array(target),
    targetCount: count,
    preview: z.array(
      z
        .object({
          field: text,
          label: z.string(),
          value: z.string(),
          valueText: z.string().nullable(),
          currentText: z.string().nullable(),
          technical: z.boolean(),
          unchanged: z.boolean(),
          references: z.array(target),
        })
        .strict(),
    ),
  })
  .strict()
  .refine((data) => data.targets.length === data.targetCount);
const frame = z
  .object({
    v: z.literal(1),
    seq: count.positive(),
    requestId: z.string().regex(/^[a-f0-9]{32}$/),
  })
  .strict();
const usage = z
  .object({
    step: count.positive(),
    meter: z.enum(['actual', 'estimated', 'unknown']),
    inputTokens: count.nullable(),
    outputTokens: count.nullable(),
  })
  .strict()
  .refine((data) =>
    data.meter === 'unknown'
      ? data.inputTokens === null && data.outputTokens === null
      : data.inputTokens !== null && data.outputTokens !== null,
  );
const event = z.discriminatedUnion('type', [
  frame.extend({
    type: z.literal('start'),
    data: z.object({ conversationId: id, messageId: id }).strict(),
  }),
  frame.extend({
    type: z.literal('search'),
    data: z
      .object({
        matches: z.array(
          z
            .object({
              routeKey: text,
              summary: z.string(),
              effect: z.enum(['read', 'write']),
            })
            .strict(),
        ),
        modules: z.array(
          z.object({ module: text, name: z.string(), count }).strict(),
        ),
      })
      .strict(),
  }),
  frame.extend({
    type: z.literal('tool_start'),
    data: z.object({ callId: text, routeKey: text }).strict(),
  }),
  frame.extend({
    type: z.literal('tool_end'),
    data: z.object({ callId: text, truncated: z.boolean() }).strict(),
  }),
  frame.extend({ type: z.literal('delta'), data: z.object({ text }).strict() }),
  frame.extend({ type: z.literal('usage'), data: usage }),
  frame.extend({ type: z.literal('waiting'), data: proposal }),
  frame.extend({
    type: z.literal('done'),
    data: z.object({ state: z.literal('completed') }).strict(),
  }),
  frame.extend({
    type: z.literal('error'),
    data: z
      .object({
        state: z.enum(['failed', 'unknown']),
        errorText: text.nullable(),
        code: z
          .number()
          .int()
          .refine((code) => code !== 0),
      })
      .strict(),
  }),
  frame.extend({
    type: z.literal('cancelled'),
    data: z.object({ state: z.literal('cancelled') }).strict(),
  }),
]);

export type ChatEvent = z.infer<typeof event>;
const maxFrameLength = 1024 * 1024;

export function createChatStream(
  key: AiChatApi.TurnKey,
  current: () => boolean,
  receive: (
    event: ChatEvent,
    step: { missedRead: boolean; newStep: boolean },
  ) => void,
) {
  const controller = new AbortController();
  let buffer = '';
  let next = 1;
  let step = 1;
  let terminal = false;
  let afterUsage = false;
  const reading = new Set<string>();
  function active() {
    return !controller.signal.aborted && current();
  }
  function parse(raw: string) {
    if (raw.length > maxFrameLength) throw new RangeError('SSE frame too long');
    const lines = raw
      .split(/\r?\n/)
      .filter((line) => line && !line.startsWith(':'));
    if (lines.length === 0) return;
    // SSE field order is independent of the event sequence.
    const sequence = lines.find((line) => line.startsWith('id:'));
    const name = lines.find((line) => line.startsWith('event:'));
    const payload = lines.find((line) => line.startsWith('data:'));
    if (terminal || lines.length !== 3 || !sequence || !name || !payload)
      throw new Error('Invalid SSE frame');
    const item = event.parse(JSON.parse(payload.slice(5)));
    if (
      item.requestId !== key.requestId ||
      item.seq !== next ||
      sequence.replace(/^id: ?/, '') !== String(next) ||
      name.replace(/^event: ?/, '') !== item.type ||
      (next === 1) !== (item.type === 'start')
    )
      throw new Error('Unexpected SSE sequence');
    // A rejected read has no tool_end. The next model step may have no text.
    const output = item.type === 'delta' || item.type === 'usage';
    const newStep = output && afterUsage;
    const missedRead = output && reading.size > 0;
    if (missedRead) reading.clear();
    if (output) afterUsage = item.type === 'usage';
    switch (item.type) {
      case 'done':
      case 'waiting': {
        if (reading.size > 0) throw new Error('Unfinished call');
        terminal = true;
        break;
      }
      case 'start': {
        if (item.data.conversationId !== key.conversationId)
          throw new Error('Wrong conversation');
        break;
      }
      case 'tool_end': {
        if (!reading.delete(item.data.callId))
          throw new Error('Unmatched call');
        break;
      }
      case 'tool_start': {
        if (reading.has(item.data.callId)) throw new Error('Duplicate call');
        reading.add(item.data.callId);
        break;
      }
      case 'usage': {
        if (item.data.step !== step++) throw new Error('Unexpected usage step');
        break;
      }
      case 'cancelled':
      case 'error': {
        terminal = true;
      }
    }
    next++;
    receive(item, { newStep, missedRead });
  }
  return {
    signal: controller.signal,
    stop() {
      controller.abort();
    },
    push(chunk: string) {
      if (!active()) return;
      const parts = (buffer + chunk).split(/\r?\n\r?\n/);
      buffer = parts[parts.length - 1]!;
      for (const part of parts.slice(0, -1)) {
        if (!active()) return;
        parse(part);
      }
      if (buffer.length > maxFrameLength)
        throw new RangeError('SSE frame too long');
    },
    finish() {
      if (active() && (!terminal || buffer.length > 0))
        throw new Error('Incomplete SSE stream');
    },
  };
}

// A lost receipt can only be recovered by reading the action.
export function decideOnce() {
  const decisions = new Map<string, 'rejectOnly' | 'submitted'>();
  function decide(
    id: string,
    choice: 'approve' | 'reject',
    send: () => Promise<AiChatApi.Action>,
  ) {
    const state = decisions.get(id);
    if (
      state === 'submitted' ||
      (state === 'rejectOnly' && choice === 'approve')
    )
      return;
    decisions.set(id, 'submitted');
    return send();
  }
  decide.submitted = (id: string) => decisions.get(id) === 'submitted';
  decide.rejectOnly = (id: string) => decisions.get(id) === 'rejectOnly';
  decide.denyApproval = (id: string) => decisions.set(id, 'rejectOnly');
  return decide;
}
