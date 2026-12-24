import { join } from 'node:path';

import { capturePageEvidence } from './evidence.mjs';
import { ensurePageInventory } from './page-inventory.mjs';

export default async function runPages(api) {
  const { page, goto, test, assert, output } = api;
  const entries = await ensurePageInventory(api, { refresh: true });
  for (const [index, entry] of entries.entries()) {
    await test(`${entry.name}：页面、初始请求与可见操作`, async () => {
      await goto(entry.path);
      const main = page.locator('#__vben_main_content');
      await main.waitFor();
      const snapshot = await main.ariaSnapshot();
      const file = String(index + 1).padStart(2, '0');
      await capturePageEvidence(page, join(output, file));
      assert(!snapshot.includes('即将推出'), '页面仍为占位页');
      assert(!snapshot.includes('哎呀！未找到页面'), '路由没有对应页面');
      assert(snapshot.length > 30, '页面内容为空');
    });
  }
}
