import { expect, it, vi } from 'vitest';

import {
  useDataFormSchema,
  useTypeFormSchema,
} from '../../dushan-frontend/apps/web-ele/src/views/system/dict/data';

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

it.each([
  ['字典类型表单', useTypeFormSchema],
  ['字典数据表单', useDataFormSchema],
])('%s 备注字段限制 500 字并允许空值与 null', (_label, getSchema) => {
  const schema = getSchema();
  const remarkField = schema.find((item) => item.fieldName === 'remark');
  expect(remarkField).toBeDefined();
  expect(remarkField?.componentProps).toMatchObject({
    maxlength: 500,
    showWordLimit: true,
  });

  const rules = remarkField?.rules as { safeParse: (v: unknown) => { success: boolean } };
  expect(typeof rules?.safeParse).toBe('function');
  expect(rules.safeParse(undefined).success).toBe(true);
  expect(rules.safeParse(null).success).toBe(true);
  expect(rules.safeParse('a'.repeat(500)).success).toBe(true);
  expect(rules.safeParse('a'.repeat(501)).success).toBe(false);
});
