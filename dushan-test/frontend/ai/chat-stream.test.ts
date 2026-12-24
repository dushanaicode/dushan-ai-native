import { describe, expect, it, vi } from 'vitest';

import {
  createChatStream,
  decideOnce,
} from '../../../dushan-frontend/apps/web-ele/src/services/ai/chat-stream';

const key = { conversationId: '72001', requestId: '1'.repeat(32) };
function frame(seq: number, type: string, data: object) {
  return [
    'id: ' + seq,
    'event: ' + type,
    'data: ' +
      JSON.stringify({ v: 1, seq, requestId: key.requestId, type, data }),
    '',
    '',
  ].join('\r\n');
}
const start = frame(1, 'start', {
  conversationId: key.conversationId,
  messageId: '76002',
});
const delta = frame(2, 'delta', { text: '查到了\n三条' });
const done = frame(3, 'done', { state: 'completed' });
function setup() {
  let employee = 'one';
  const receive = vi.fn();
  const stream = createChatStream(key, () => employee === 'one', receive);
  return {
    stream,
    receive,
    switchEmployee: () => {
      employee = 'two';
    },
  };
}
describe('employee chat stream', () => {
  it('keeps partial lines and accepts multiple events, comments and mixed line endings', () => {
    const input =
      ': ping\n\n' + start + ': ok\r\n' + delta.replaceAll('\r\n', '\n') + done;
    for (let i = 0; i <= input.length; i++) {
      const { stream, receive } = setup();
      stream.push(input.slice(0, i));
      stream.push(input.slice(i));
      stream.finish();
      expect(receive.mock.calls.map(([item]) => item.type)).toEqual([
        'start',
        'delta',
        'done',
      ]);
      expect(receive.mock.calls[1]![0].data.text).toBe('查到了\n三条');
    }
  });
  it('accepts the server field order with the id after the payload', () => {
    const { stream, receive } = setup();
    const input = [start, delta, done]
      .map((raw) => raw.replace(/^(id: \d+)\r\n(.+\r\n.+)/, '$2\r\n$1'))
      .join('');
    stream.push(input);
    stream.finish();
    expect(receive.mock.calls.map(([item]) => item.seq)).toEqual([1, 2, 3]);
  });
  it.each([
    ['duplicate field', start.replace('event: start', 'id: 1')],
    ['extra field', 'id: 1\r\n' + start],
    ['gap', start + done],
    ['repeat', start + start],
    ['wrong id', start.replace('id: 1', 'id: 2')],
    ['another request', start.replace(key.requestId, '0'.repeat(32))],
    ['another conversation', start.replace('72001', '72002')],
    ['invalid event', start + frame(2, 'execute', {})],
    ['invalid payload', start + frame(2, 'delta', { text: '' })],
    [
      'extra terminal',
      start + delta + done + frame(4, 'cancelled', { state: 'cancelled' }),
    ],
    [
      'unmatched call',
      start + frame(2, 'tool_end', { callId: '1', truncated: false }),
    ],
    ['oversize', 'x'.repeat(1024 * 1024 + 1)],
  ])('rejects %s', (_, input) => {
    expect(() => setup().stream.push(input)).toThrow();
  });
  it.each([start, start + delta, start + delta + done.slice(0, -1)])(
    'rejects EOF before a complete terminal frame',
    (input) => {
      const { stream } = setup();
      stream.push(input);
      expect(() => stream.finish()).toThrow('Incomplete');
    },
  );
  describe('waiting proposals', () => {
    const preview = [
      {
        field: 'body.status',
        label: '状态',
        value: '1',
        valueText: '开启',
        currentText: '关闭',
        technical: false,
        unchanged: false,
        references: [],
      },
      {
        field: 'body.name',
        label: '名称',
        value: '"8"',
        valueText: null,
        currentText: null,
        technical: false,
        unchanged: false,
        references: [],
      },
    ];
    const proposal = {
      id: '95001',
      routeKey: 'PUT /admin-api/product/brand/update',
      summary: '编辑品牌',
      caution: null,
      argumentHash: 'a'.repeat(64),
      definitionHash: 'b'.repeat(64),
      expiresAt: '2026-12-22T18:05:00',
      targets: [
        { label: '编号', id: '790864656264368128', name: '青石' },
        { label: '编号', id: '12', name: null },
      ],
      targetCount: 2,
      preview,
    };
    const target = proposal.targets[0]!;
    const batch = {
      targets: Array.from({ length: 21 }, (_, i) => ({
        ...target,
        id: String(i + 1),
      })),
      targetCount: 21,
    };
    it.each([
      proposal,
      { ...proposal, targets: [target], targetCount: 1, preview: [preview[0]] },
      { ...proposal, ...batch, preview: [], caution: 'Check the refund' },
    ])(
      'keeps the full preview and unchanged flags for $targetCount target(s)',
      (data) => {
        const { stream, receive } = setup();
        stream.push(start + frame(2, 'waiting', data));
        stream.finish();
        expect(receive.mock.calls[1]![0].data).toEqual(data);
      },
    );

    it('rejects malformed targets, inconsistent counts and invalid preview fields', () => {
      for (const override of [
        { preview: [{ ...preview[0], technical: undefined }] },
        { preview: [{ ...preview[0], technical: 1 }] },
        { targets: batch.targets.slice(0, 20), targetCount: 21 },
        { preview: [{ ...preview[0], unchanged: undefined }] },
        { preview: [{ ...preview[0], unchanged: 'false' }] },
        {
          preview: [
            { ...preview[0], references: [{ ...target, id: 'invalid' }] },
          ],
        },
        { caution: undefined },
        { caution: 4 },
        { targetCount: undefined },
        { targetCount: -1 },
        { targetCount: 2.5 },
        { targetCount: 1 },
        { targets: undefined },
        { targets: [...batch.targets, target], targetCount: 21 },
        { targets: [target, { ...target, id: 'not-a-number' }] },
        { targets: [target, { ...target, id: '1'.repeat(20) }] },
        { targets: [target, { ...target, label: null }] },
        { targets: [target, { ...target, name: undefined }] },
        { targets: [target, { ...target, extra: true }] },
        { preview: [{ ...preview[0], valueText: undefined }] },
        { preview: [{ ...preview[0], currentText: undefined }] },
        { preview: [{ ...preview[0], currentText: 1 }] },
      ]) {
        const invalid = frame(2, 'waiting', { ...proposal, ...override });
        expect(() => setup().stream.push(start + invalid)).toThrow();
      }
    });
  });
  it('closes a missed read even when the next step starts with usage and no delta', () => {
    const { stream, receive } = setup();
    const usage = { meter: 'actual', inputTokens: 10, outputTokens: 2 };
    stream.push(
      start +
        frame(2, 'usage', { ...usage, step: 1 }) +
        frame(3, 'tool_start', { callId: 'one', routeKey: 'GET /read' }) +
        frame(4, 'usage', { ...usage, step: 2 }) +
        frame(5, 'tool_start', { callId: 'two', routeKey: 'GET /read' }) +
        frame(6, 'tool_end', { callId: 'two', truncated: false }) +
        frame(7, 'delta', { text: 'Answer' }) +
        frame(8, 'usage', { ...usage, step: 3 }) +
        frame(9, 'done', { state: 'completed' }),
    );
    stream.finish();
    expect(
      receive.mock.calls
        .filter(([, step]) => step.missedRead)
        .map(([item]) => item.seq),
    ).toEqual([4]);
  });
  it('aborts transport and ignores late chunks after stop', () => {
    const { stream, receive } = setup();
    stream.push(start);
    stream.stop();
    stream.push(delta + done);
    expect(stream.signal.aborted).toBe(true);
    expect(receive).toHaveBeenCalledTimes(1);
  });
  it('drops old employee fragments even across a split event', () => {
    const { stream, receive, switchEmployee } = setup();
    stream.push(start + delta.slice(0, -2));
    switchEmployee();
    stream.push(delta.slice(-2) + done);
    expect(receive).toHaveBeenCalledTimes(1);
  });
  it('never submits twice while pending or after a lost receipt', async () => {
    const decide = decideOnce();
    const send = vi.fn().mockRejectedValue(new Error('disconnected'));
    const first = decide('95001', 'approve', send);
    expect(decide('95001', 'approve', send)).toBeUndefined();
    await expect(first).rejects.toThrow('disconnected');
    expect(decide('95001', 'approve', send)).toBeUndefined();
    expect(decide.submitted('95001')).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
  });
});

it('accepts a nullable error explanation and rejects missing or non-text explanations', () => {
  for (const errorText of [null, 'Please check the key']) {
    const { stream, receive } = setup();
    const data = { state: 'failed', code: 1_022_014, errorText };
    stream.push(start + frame(2, 'error', data));
    stream.finish();
    expect(receive.mock.calls.at(-1)![0].data).toEqual(data);
  }
  for (const errorText of [undefined, 3]) {
    const { stream } = setup();
    expect(() =>
      stream.push(
        start +
          frame(2, 'error', { state: 'failed', code: 1_022_014, errorText }),
      ),
    ).toThrow();
  }
});
