import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';

import { controls } from './ui.mjs';

export default async function runWebsocket(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  const broadcast = () =>
    ui.responseDuring('/admin-api/infra/websocket/broadcast', 'POST', () =>
      ui
        .main()
        .getByRole('button', {
          name: '向同类用户全体广播（仅调试连接）',
          exact: true,
        })
        .click(),
    );
  page.setDefaultTimeout(30_000);
  await api.login();
  await goto('/infra/webSocket');
  await page.waitForTimeout(1500);
  await settle();
  await page.reload();
  await settle();
  const received = () =>
    ui
      .main()
      .locator('.el-card')
      .filter({ has: page.getByText('接收日志', { exact: true }) });
  await test('WebSocket：真实连接与手动心跳', async () => {
    await ui.main().getByText('已连接', { exact: true }).waitFor();
    await ui
      .main()
      .getByRole('button', { name: '发送直连消息', exact: true })
      .click();
    await received().getByText(/pong/).first().waitFor();
  });
  await test('WebSocket：HTTP 广播送达到接收面板', async () => {
    await goto('/infra/webSocket');
    await ui.main().getByText('已连接', { exact: true }).waitFor();
    const message = JSON.stringify({
      type: 'broadcast',
      payload: { title: 'QA广播', content: 'QA-broadcast-delivered' },
    });
    await ui.main().locator('textarea').nth(1).fill(message);
    assert((await broadcast()).accepted > 0);
    await received()
      .getByText(/QA-broadcast-delivered/)
      .waitFor();
  });
  await test('WebSocket：HTTP 定向消息送达到当前用户', async () => {
    await ui.main().getByRole('combobox').last().press('Enter');
    await page.getByRole('option', { name: '管理员', exact: true }).click();
    await ui
      .main()
      .locator('textarea')
      .nth(2)
      .fill(
        JSON.stringify({
          type: 'notice_message',
          payload: { content: 'QA-target-delivered' },
        }),
      );
    const receipt = await ui.responseDuring(
      '/admin-api/infra/websocket/send-to-user',
      'POST',
      () =>
        ui.main().getByRole('button', { name: '发送给用户', exact: true }).click(),
    );
    assert(receipt.accepted > 0);
    await received()
      .getByText(/QA-target-delivered/)
      .waitFor();
  });
  await test('WebSocket：令牌真实过期、静默续期后继续收消息', async () => {
    const clientRes = await api.request(
      '/admin-api/system/oauth2/client/get?id=10100000080001',
    );
    assert.equal(clientRes.body.code, 0);
    assert.equal(
      clientRes.body.data.accessTokenValiditySeconds,
      20,
      '短令牌测试前提未生效',
    );

    const authBeforeReset = api.getAuthorization();
    const rotationsBeforeReset = api.getTokenRotations().length;
    // 清空持久存储与 Cookie，再离开当前文档卸载 Pinia 内存会话，确保重新登录签发短寿命新令牌。
    await settle();
    await page.evaluate(() => {
      localStorage.clear();
      sessionStorage.clear();
    });
    await api.context.clearCookies();
    await page.goto('about:blank');

    const loginResult = await api.login();
    assert.equal(
      loginResult.freshLogin,
      true,
      '重建短寿命会话时必须实际经过登录表单签发新令牌，不得沿用旧会话',
    );
    assert.ok(
      loginResult.loginData !== null &&
        typeof loginResult.loginData === 'object' &&
        Number.isSafeInteger(loginResult.loginData.expiresTime),
      '短寿命登录响应缺少有效 expiresTime',
    );
    const remainingMs = loginResult.loginData.expiresTime - Date.now();
    assert.ok(
      remainingMs > 0 && remainingMs <= 30_000,
      `新签发令牌剩余寿命不在短寿命区间内（实际 ${remainingMs}ms）`,
    );
    const shortTokenAuth = api.getAuthorization();
    assert.notEqual(
      shortTokenAuth,
      authBeforeReset,
      '重建短寿命会话后 Authorization 必须切换为新签发令牌',
    );
    const rotationsAfterFreshLogin = api.getTokenRotations().length;
    assert.ok(
      rotationsAfterFreshLogin > rotationsBeforeReset,
      '重建短寿命会话必须产生新的令牌签发记录',
    );

    await goto('/infra/webSocket');
    await ui.main().getByText('已连接', { exact: true }).waitFor();

    const refreshResponse = await page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname.endsWith('/auth/refresh-token') &&
        response.request().method() === 'POST',
      { timeout: 45_000 },
    );
    const refreshBody = await refreshResponse.json();
    assert.equal(refreshBody.code, 0, '静默续期接口必须返回成功');
    await settle();
    const refreshCompletedAt = new Date().toISOString();
    assert.ok(
      api.getTokenRotations().length > rotationsAfterFreshLogin,
      '未观测到续期后的令牌轮换记录',
    );
    assert.notEqual(
      api.getAuthorization(),
      shortTokenAuth,
      '续期后执行器捕获的 Authorization 必须同步更新为新令牌',
    );

    await ui.main().getByText('已连接', { exact: true }).waitFor();
    const marker = `QA-after-expiry-${Date.now()}`;
    await ui
      .main()
      .locator('textarea')
      .nth(1)
      .fill(
        JSON.stringify({
          type: 'broadcast',
          payload: { content: marker },
        }),
      );
    assert((await broadcast()).accepted > 0);
    await received().getByText(marker).waitFor();
    assert.equal(
      await page
        .locator('.el-message')
        .filter({ hasText: /过期|失效/ })
        .count(),
      0,
    );
    await writeFile(
      join(output, 'after-expiry.txt'),
      `refreshCompletedAt=${refreshCompletedAt}\n消息已接收`,
    );
  });
  await test('WebSocket：手动断开和重连', async () => {
    await ui.main().getByRole('button', { name: '断开', exact: true }).click();
    await ui.main().getByRole('button', { name: '连接', exact: true }).click();
    await ui.main().getByText('已连接', { exact: true }).waitFor();
    await ui
      .main()
      .getByRole('button', { name: '发送直连消息', exact: true })
      .click();
    await received().getByText(/pong/).first().waitFor();
  });
}
