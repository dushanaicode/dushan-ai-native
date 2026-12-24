import { join } from 'node:path';

import { atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import { closeActor, observeActor } from './recovery.mjs';
import { controls } from './ui.mjs';

export default async function runAppearance(api) {
  const { page, goto, test, assert, work, output } = api;
  const ui = controls(page, assert);
  await test('明暗主题：表单空画布和 Jaeger 内页同步', async () => {
    const originalDark = await page
      .locator('html')
      .evaluate((element) => element.classList.contains('dark'));
    const samples = [];
    for (const dark of [true, false]) {
      await goto('/infra/build');
      if (
        (await page
          .locator('html')
          .evaluate((element) => element.classList.contains('dark'))) !== dark
      ) {
        await page
          .getByRole('button', { name: dark ? 'dark' : 'light', exact: true })
          .click();
        await page.waitForTimeout(300);
      }
      const color = await ui
        .main()
        .locator('._fc-m-drag')
        .evaluate((element) => getComputedStyle(element).backgroundColor);
      await capturePageEvidence(page, join(output, dark ? 'builder-dark' : 'builder-light'));
      await goto('/infra/monitor-dashboard');
      const frame = page.frameLocator('iframe');
      await frame
        .getByRole('textbox', { name: 'Lookup by Trace ID...' })
        .waitFor({ timeout: 20_000 });
      const pressed = await frame
        .getByRole('button', { name: 'Toggle color mode' })
        .getAttribute('aria-pressed');
      assert.equal(pressed, String(dark));
      samples.push({ dark, color, jaegerDark: pressed });
    }
    assert.notEqual(samples[0].color, samples[1].color);
    await atomicWriteJson(join(output, 'themes.json'), samples);
    if (originalDark)
      await page.getByRole('button', { name: 'dark', exact: true }).click();
  });
  await test('布局：手机、平板和桌面列表无页面级横向溢出', async () => {
    for (const [width, height] of [
      [390, 844],
      [768, 1024],
      [1600, 1000],
    ]) {
      await page.setViewportSize({ width, height });
      await goto('/system/user');
      await page.waitForTimeout(350);
      const size = await page.evaluate(() => ({
        width: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
      }));
      assert(size.scrollWidth <= size.width + 2, JSON.stringify(size));
      await capturePageEvidence(page, join(output, `user-${width}`));
    }
  });
  await test('代码生成：补充接口验证 ZIP 实际内容', async () => {
    const state = await api.readRunState('infra-state.json');
    const bytes = await api.binary(
      `/admin-api/infra/codegen/download?tableId=${state.codegen.id}`,
    );
    assert.equal(bytes.subarray(0, 2).toString(), 'PK');
    return {
      bytes: bytes.length,
      source: 'browser-api',
    };
  });
  await test('已关闭登录能力：注册和第三方入口不显示', async () => {
    const actor = await api.context.browser().newContext();
    let audit;
    try {
      const login = await actor.newPage();
      audit = await observeActor(login, api.routeFor, api.server.origin);
      await login.goto(api.routeUrl('/auth/login'));
      await login.getByPlaceholder('请输入用户名').waitFor();
      assert.equal(
        await login.getByText('创建账号', { exact: true }).count(),
        0,
      );
      assert.equal(
        await login.getByText('其他登录方式', { exact: true }).count(),
        0,
      );
      await capturePageEvidence(login, join(output, 'login-disabled-features'));
    } finally {
      await closeActor(actor, audit, api.actorFailure);
    }
  });
}
