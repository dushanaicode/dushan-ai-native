import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, it } from 'vitest';

it('表单构建页报错文案为清晰中文，不包含连续问号乱码', () => {
  const source = readFileSync(
    resolve(
      dirname(fileURLToPath(import.meta.url)),
      '../../dushan-frontend/apps/web-ele/src/views/infra/build/index.vue',
    ),
    'utf8',
  );
  expect(source).not.toMatch(/\?{2,}/);
  const thrown = [...source.matchAll(/throw new Error\(['"]([^'"]+)['"]\)/g)].map(
    (match) => match[1],
  );
  expect(thrown).toHaveLength(2);
  for (const message of thrown) {
    expect(message).toMatch(/[\u4E00-\u9FA5]/);
  }
});
