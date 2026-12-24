import { join } from 'node:path';

import docs from './docs-finalize.mjs';
import { capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runPrimaryFinish(api) {
  const { page, test, assert, goto, settle, output } = api;
  const ui = controls(page, assert);
  await api.verifySiteBinding();
  await api.login();
  await docs(api);
  await test('缓存管理：普通走查仅校验清空当前库确认弹窗并取消', async () => {
    await api.verifySiteBinding();
    let clearAllCalls = 0;
    const trackClearAll = (request) => {
      if (
        new URL(request.url()).pathname ===
          '/admin-api/infra/cache/monitor/clear-cache-all' &&
        request.method() === 'DELETE'
      ) {
        clearAllCalls += 1;
      }
    };
    page.on('request', trackClearAll);
    try {
      await goto('/infra/monitor/redis-cache');
      await ui
        .main()
        .getByRole('button', { name: '清空当前库', exact: true })
        .click();
      const prompt = page.getByRole('alertdialog', {
        name: '清空当前 Redis 库',
      });
      await prompt.waitFor({ state: 'visible' });
      assert((await prompt.innerText()).includes('FLUSHDB'));
      await prompt.getByRole('textbox', { name: '请输入 CLEAR' }).fill('CLEAR');
      await prompt.getByRole('button', { name: '取消', exact: true }).click();
      await prompt.waitFor({ state: 'hidden' });
      await settle();
      assert.equal(
        clearAllCalls,
        0,
        '普通走查取消清空当前库后不得触发 clear-cache-all 请求',
      );
      await capturePageEvidence(page, join(output, 'clear-all-cancelled'));
    } finally {
      page.off('request', trackClearAll);
    }
  });
}
