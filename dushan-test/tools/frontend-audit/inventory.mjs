import { join } from 'node:path';

import { capturePageEvidence } from './evidence.mjs';

export default async function runInventory({ page, login, test, output }) {
  await test('真实登录与初始菜单', async () => {
    await login();
    await capturePageEvidence(page, join(output, 'home'));
  });
}
