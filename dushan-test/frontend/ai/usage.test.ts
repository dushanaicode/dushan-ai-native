import { h, render } from 'vue';

import { expect, it, vi } from 'vitest';

import {
  useGridColumns as usageColumns,
  useGridFormSchema as usageFilters,
} from '#/views/ai/usage/data';

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

it('shows staff and model names while filtering usage by ID', () => {
  const columns = usageColumns()!.map((column) => column.field);
  expect(columns).toEqual(expect.arrayContaining(['userName', 'modelName']));
  expect(columns).not.toContain('userId');
  expect(columns).not.toContain('modelId');
  expect(usageFilters().map((field) => field.fieldName)).toEqual([
    'period',
    'userId',
    'modelId',
  ]);
});

it('shows a public explanation before the usage error code', () => {
  const column = usageColumns()!.find((item) => item.field === 'errorCode')!;
  const slot = column.slots!.default;
  if (typeof slot !== 'function') throw new TypeError('Missing error cell');
  const root = document.createElement('div');
  for (const errorText of ['Check the key', null]) {
    const nodes = slot({
      row: { state: 'failed', errorCode: 1_022_014, errorText },
    } as Parameters<typeof slot>[0]);
    render(h('div', nodes), root);
    expect(root.textContent).toBe((errorText ?? 'ai.failureHint') + '1022014');
    expect(root.querySelector('.text-muted-foreground')?.textContent).toBe(
      '1022014',
    );
  }
  render(null, root);
});
