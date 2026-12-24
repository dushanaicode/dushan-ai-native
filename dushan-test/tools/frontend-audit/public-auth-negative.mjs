import { join } from 'node:path';

import { apiRecord, atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runPublicAuthNegative(api) {
  const { page, goto, test, assert, output, settle, server } = api;
  const ui = controls(page, assert);
  await goto('/home');
  const cases = [
    [
      '错误短信码不能登录', 1_002_014_000,
      '/system/auth/sms-login',
      'POST',
      { mobile: '13900139099', code: '000000' },
    ],
    [
      '错误重置码不能更改密码', 1_002_000_011,
      '/system/auth/reset-password',
      'POST',
      {
        channel: 'sms',
        mobile: '13900139099',
        code: '000000',
        password: 'QAInvalidReset123',
      },
    ],
    [
      '无效社交状态不能登录', 1_004_002,
      '/system/auth/social-login',
      'POST',
      { type: 20, code: 'qa-invalid', state: 'qa-invalid' },
    ],
    ['禁用验证码获取', 1_002_006, '/system/captcha/get', 'POST', { purpose: 'login' }],
    [
      '无效验证码校验', 1_002_006,
      '/system/captcha/check',
      'POST',
      { purpose: 'login', challengeId: 'qa-invalid', answer: {} },
    ],
    [
      '未配置社交渠道跳转', 1_004_002,
      `/system/auth/social-auth-redirect?type=20&redirectUri=${encodeURIComponent(
        `${server.origin}/auth/social-login`,
      )}`,
      'POST',
    ],
    [
      '无效 GET 社交回调', 1_004_002,
      '/system/auth/social-callback?state=qa-invalid&code=qa-invalid',
      'GET',
    ],
    [
      '无效 POST 社交回调', 1_004_002,
      '/system/auth/social-callback',
      'POST',
      undefined,
      { state: 'qa-invalid', code: 'qa-invalid' },
    ],
    ['无效短信签名回调', 1_004_002, '/system/sms/callback?token=qa-invalid', 'POST', []],
  ];
  const observations = [];
  for (const [name, expectedCode, path, method, data, form] of cases) {
    await test(
      `公开接口拒绝分支：${name}`,
      async () => {
        const response = await api.request(`/admin-api${path}`, {
          method,
          expectedCode,
          data,
          form,
          auth: false,
          credentials: 'omit',
        });
        observations.push(apiRecord(method, `/admin-api${path.split('?')[0]}`, response));
        assert.equal(response.http, 200);
        assert.equal(response.body.code, expectedCode, '公开接口拒绝原因不符');
        return observations.at(-1);
      },
    );
  }
  // 登录和找回共用手机号冷却时间，分别使用未绑定的号码。
  for (const [name, path, data] of [
    ['登录', 'send-sms-code', { mobile: '13900139098', scene: 21 }],
    [
      '找回密码',
      'send-password-reset-code',
      { channel: 'sms', mobile: '13900139097' },
    ],
  ]) {
    await test(`${name}：未绑定目标不泄露账号存在性`, async () => {
      const response = await api.request(`/admin-api/system/auth/${path}`, {
        method: 'POST',
        auth: false,
        credentials: 'omit',
        data,
      });
      assert.equal(response.body.code, 0);
      assert([4, 5, 6].includes(response.body.data));
      observations.push(apiRecord('POST', `/admin-api/system/auth/${path}`, response));
    });
  }
  await atomicWriteJson(join(output, 'public-boundaries.json'), observations);
  await test('退出登录：通过页头操作退出并回到登录页', async () => {
    await goto('/home');
    const buttons = page.getByRole('banner').getByRole('button');
    const logout = buttons.nth((await buttons.count()) - 2);
    await logout.hover();
    await page.waitForTimeout(400);
    await capturePageEvidence(page, join(output, 'header-controls'));
    await logout.click();
    const logoutDialog = page.getByRole('dialog', {
      name: '提示',
      exact: true,
    });
    await logoutDialog.waitFor({ state: 'visible', timeout: 8000 });
    assert.ok(
      (await logoutDialog.innerText()).includes('是否退出登录？'),
      '未弹出退出登录确认弹窗',
    );
    await ui.responseDuring('/admin-api/system/auth/logout', 'POST', () =>
      logoutDialog.getByRole('button', { name: '确认', exact: true }).click(),
    );
    await logoutDialog.waitFor({ state: 'hidden', timeout: 8000 });
    await page.getByPlaceholder('请输入用户名').waitFor();
    await settle();
  });
}
