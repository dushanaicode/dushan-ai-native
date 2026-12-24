import { join } from 'node:path';

import { apiRecord, atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';
import { prepareUserImportFixtures } from './user-import-fixtures.mjs';

export default async function runProfileProbes(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  let fixtures = null;
  const ensureFixtures = async () => {
    if (fixtures === null) {
      fixtures = await prepareUserImportFixtures(api, {
        scope: 'profile-probes',
      });
    }
    return fixtures;
  };
  await test('个人中心：基本资料保存与还原', async () => {
    await goto('/profile');
    const field = ui.main().getByRole('textbox', { name: '地址', exact: true });
    const old = await field.inputValue();
    await field.fill('QA 浏览器测试地址');
    await ui
      .main()
      .getByRole('tabpanel', { name: '基本信息', exact: true })
      .getByRole('button', { name: '保存', exact: true })
      .click();
    await settle();
    await page.reload();
    await settle();
    assert.equal(await field.inputValue(), 'QA 浏览器测试地址');
    await field.fill(old);
    await ui
      .main()
      .getByRole('tabpanel', { name: '基本信息', exact: true })
      .getByRole('button', { name: '保存', exact: true })
      .click();
    await settle();
  });
  await test('个人中心：在线设备信息', async () => {
    await goto('/profile');
    await ui.main().getByRole('tab', { name: '在线设备', exact: true }).click();
    await settle();
    await capturePageEvidence(page, join(output, 'online-devices'));
    const body = await ui.main().innerText();
    assert(body.includes('127.0.0.1'));
    assert(/Chrome|Windows/.test(body));
  });
  await test('用户导入：前端文件丢失后的独立浏览器 API 验证', async () => {
    await goto('/system/user');
    const prepared = await ensureFixtures();
    const result = await api.upload(
      '/admin-api/system/user/import',
      prepared.importFile,
      { updateSupport: false },
    );
    await atomicWriteJson(
      join(output, 'import-result.json'),
      apiRecord('POST', '/admin-api/system/user/import', result),
    );
    assert.equal(result.body.code, 0);
    assert(result.body.data.createUsernames.includes(prepared.importUsername));
  });
  await test('用户导入：重复数据与允许更新 API 边界', async () => {
    await goto('/system/user');
    const prepared = await ensureFixtures();
    const duplicate = await api.upload(
      '/admin-api/system/user/import',
      prepared.importFile,
      { updateSupport: false },
    );
    assert.equal(duplicate.body.code, 0);
    assert(duplicate.body.data.failureUsernames[prepared.importUsername]);
    const update = await api.upload(
      '/admin-api/system/user/import',
      prepared.updateFile,
      { updateSupport: true },
    );
    assert.equal(update.body.code, 0);
    assert(update.body.data.updateUsernames.includes(prepared.importUsername));
    await atomicWriteJson(join(output, 'import-boundaries.json'), {
      duplicate: apiRecord('POST', '/admin-api/system/user/import', duplicate),
      update: apiRecord('POST', '/admin-api/system/user/import', update),
    });
  });
  const core = await api.readRunState('core-state.json');
  const account = await api.readRunState('accounts-state.json');
  const infra = await api.readRunState('infra-state.json');
  for (const probe of [
    { path: '/system/auth/codes', method: 'GET' },
    { path: '/system/auth/registration-enabled', method: 'GET' },
    { path: '/system/dict/type/simple-list', method: 'GET' },
    { path: '/system/mail/template/simple-list', method: 'GET' },
    { path: '/system/area/get-by-ip?ip=127.0.0.1', method: 'GET' },
    {
      path: `/system/permission/list-role-menus-by-ids?roleIds=${core.role.id}`,
      method: 'GET',
    },
    {
      path: `/system/sms/channel/callback-url?id=${account.smsChannel.id}`,
      method: 'GET',
    },
    { path: '/infra/data-source/list-by-status?status=1', method: 'GET' },
    { path: '/infra/file/page?page=1&pageSize=20', method: 'GET' },
    {
      path: `/infra/file/config/test?id=${infra.fileConfig.id}`,
      method: 'POST',
    },
    { path: '/system/notification/message/get-unread-count', method: 'GET' },
    { path: '/system/notification/message/get-unread-list', method: 'GET' },
  ]) {
    await test(`补充只读接口 ${probe.path.split('?')[0]}`, async () => {
      const result = await api.request(`/admin-api${probe.path}`, {
        method: probe.method,
      });
      assert.equal(result.body.code, 0);
      return {
        source: 'browser-api',
        dataType: typeof result.body.data,
        count: Array.isArray(result.body.data)
          ? result.body.data.length
          : undefined,
      };
    });
  }
}
