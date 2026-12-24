import { join } from 'node:path';

import { atomicWriteJson, capturePageEvidence } from './evidence.mjs';

export default async function runFramesInspect(api) {
  const { page, goto, test, output } = api;
  for (const [name, path] of [
    ['docs', '/infra/docs'],
    ['monitor', '/infra/monitor-dashboard'],
  ]) {
    await test(`内嵌页检查：${name}`, async () => {
      await goto(path);
      await page.waitForTimeout(1500);
      const frames = page.frames().filter((frame) => frame !== page.mainFrame());
      await atomicWriteJson(join(output, `${name}.json`), { frames: frames.length });
      await capturePageEvidence(page, join(output, name));
    });
  }
}
