import { join } from 'node:path';

import { apiRecord, atomicWriteJson } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runFinalContracts(api) {
  const { page, goto, test, assert, settle, output, server } = api;
  const ui = controls(page, assert);
  await test('OAuth 客户端：修改名称且不改密钥的接口契约', async () => {
    await goto('/system/oauth2/client');
    const data = {
      clientId: 'qa_edit_contract',
      name: 'QA密钥编辑契约',
      logo: `${server.origin}/favicon.ico`,
      status: 1,
      userType: 2,
      accessTokenValiditySeconds: 1800,
      refreshTokenValiditySeconds: 3600,
      redirectUris: [server.origin],
      authorizedGrantTypes: ['password'],
      scopes: ['user.read'],
      autoApproveScopes: [],
      authorities: [],
      resourceIds: [],
    };
    const created = await api.request(
      '/admin-api/system/oauth2/client/create',
      {
        method: 'POST',
        data: { ...data, secret: 'QAtest-Secret-1234567890-abcdefgh!' },
      },
    );
    assert.equal(created.body.code, 0);
    const detail = await api.request(
      `/admin-api/system/oauth2/client/get?id=${created.body.data}`,
    );
    assert.equal(detail.body.code, 0, '读取新客户端失败');
    const { credentialRevision } = detail.body.data;
    assert.ok(Number.isSafeInteger(credentialRevision), '缺少有效 credentialRevision');
    const path = '/admin-api/system/oauth2/client/update';
    const response = await api.request(path, {
      method: 'PUT',
      data: { ...data, id: created.body.data, name: 'QA只改名称', credentialRevision },
    });
    await atomicWriteJson(
      join(output, 'oauth-update-contract.json'),
      apiRecord('PUT', path, response),
    );
    assert.equal(response.body.code, 0, '省略密钥应当保留原密钥');
  });
  await test(
    '验证码错误：真实账号错误短信码拒绝登录和重置',
    async () => {
      await goto('/system/user');
      const user = await api.request('/admin-api/system/user/create', {
        method: 'POST',
        data: {
          username: 'qarecovery',
          nickname: 'QA验证码用户',
          password: 'QAtest123',
          mobile: '13900139099',
        },
      });
      assert.equal(user.body.code, 0);
      const login = await api.request('/admin-api/system/auth/sms-login', {
        expectedCode: 1_002_014_000,
        method: 'POST',
        auth: false,
        credentials: 'omit',
        data: { mobile: '13900139099', code: '000000' },
      });
      const reset = await api.request('/admin-api/system/auth/reset-password', {
        expectedCode: 1_002_000_011,
        method: 'POST',
        auth: false,
        credentials: 'omit',
        data: {
          channel: 'sms',
          mobile: '13900139099',
          code: '000000',
          password: 'QAReset123!',
        },
      });
      assert.equal(login.body.code, 1_002_014_000);
      assert.equal(reset.body.code, 1_002_000_011);
      const stillValid = await api.request('/admin-api/system/auth/login', {
        method: 'POST',
        auth: false,
        credentials: 'omit',
        data: { username: 'qarecovery', password: 'QAtest123' },
      });
      assert.equal(stillValid.body.code, 0);
      assert.equal(stillValid.body.data.userId, user.body.data);
    },
  );
  await test('短信模板：停用、启用与删除', async () => {
    const suffix = Date.now().toString(36).slice(-6);
    const channelRes = await api.request('/admin-api/system/sms/channel/create', {
      method: 'POST',
      data: {
        signature: `QA短信${suffix}`,
        code: 'ALIYUN',
        apiKey: 'qa-key',
        apiSecret: 'qa-secret',
        status: 1,
        remark: '独立短信模板验证渠道',
      },
    });
    assert.equal(channelRes.body.code, 0, '创建短信渠道失败');
    const channelId = channelRes.body.data;
    let templateId = null;
    let templateDeleted = false;
    try {
      const templateRes = await api.request(
        '/admin-api/system/sms/template/create',
        {
          method: 'POST',
          data: {
            type: 1,
            status: 1,
            code: `qa_contract_sms_${suffix}`,
            name: `QA独立短信模板${suffix}`,
            content: '测试 {code}',
            apiTemplateId: 'QA_TEMPLATE',
            channelId,
          },
        },
      );
      assert.equal(templateRes.body.code, 0, '创建短信模板失败');
      templateId = templateRes.body.data;
      await goto('/system/message/sms/template');
      const toggle = ui.rows(templateId).locator('.el-switch').last();
      for (const status of [0, 1]) {
        await ui.waitSwitchReady(toggle);
        await toggle.click();
        await ui.responseDuring(
          '/admin-api/system/sms/template/update-status',
          'PUT',
          ui.confirm,
        );
        await ui.waitSwitchReady(toggle);
        await settle();
        assert.equal(
          (
            await api.request(
              `/admin-api/system/sms/template/get?id=${templateId}`,
            )
          ).body.data.status,
          status,
        );
      }
      await ui.rowButton(templateId, '删除');
      await ui.responseDuring(
        '/admin-api/system/sms/template/delete',
        'DELETE',
        () => ui.popconfirm(),
      );
      await ui.waitFullscreenLoadingHidden();
      templateDeleted = true;
    } finally {
      if (templateId !== null && !templateDeleted) {
        const cleanupTemplate = await api.request(
          `/admin-api/system/sms/template/delete?id=${templateId}`,
          { method: 'DELETE' },
        );
        assert.equal(
          cleanupTemplate.body.code,
          0,
          '清理独立短信模板失败',
        );
      }
      const cleanupChannel = await api.request(
        `/admin-api/system/sms/channel/delete?id=${channelId}`,
        { method: 'DELETE' },
      );
      assert.equal(
        cleanupChannel.body.code,
        0,
        '清理独立短信渠道失败',
      );
    }
  });
}
