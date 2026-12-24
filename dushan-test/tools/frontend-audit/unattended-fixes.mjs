import { Buffer } from 'node:buffer';

import { logoBytes, verifyDownload } from './downloads.mjs';
import { controls } from './ui.mjs';
import { prepareUserImportFixtures } from './user-import-fixtures.mjs';

export default async function run(api) {
  const { page, server, assert, test, goto, settle } = api;
  assert.notEqual(server.apiPort, 48_080);
  assert.notEqual(new URL(server.origin).port, '5777');
  const ui = controls(page, assert);
  const suffix = Date.now().toString(36).slice(-6);
  await api.login();
  const create = async (endpoint, data) => {
    const result = await api.request(`${endpoint}/create`, {
      method: 'POST',
      data,
    });
    assert.equal(result.body.code, 0);
    return result.body.data;
  };
  const save = async (endpoint) => {
    const result = await ui.responseDuring(`${endpoint}/update`, 'PUT', () =>
      ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
    );
    await ui.dialog().waitFor({ state: 'hidden' });
    await settle();
    return result;
  };

  await test('F01 部门空邮箱新增、编辑、清空', async () => {
    const endpoint = '/admin-api/system/dept';
    await goto('/system/dept');
    const id = await ui.create('新增部门', endpoint, async () => {
      await ui.select('上级部门', '顶级部门');
      await ui.fill('部门名称', `QA部门${suffix}`);
      await ui.fill('显示顺序', 1);
      await settle();
    });
    await settle();
    for (const email of ['qa@example.com', '']) {
      await ui.rowButton(id, '修改');
      await settle();
      await ui.fill('邮箱', email);
      await save(endpoint);
    }
    assert.equal(
      (await api.request(`${endpoint}/get?id=${id}`)).body.data.email,
      null,
    );
  });

  const credentials = [
    {
      title: 'F02 邮箱',
      path: '/system/message/mail/account',
      endpoint: '/admin-api/system/mail/account',
      label: '用户名',
      field: 'username',
      secretLabel: '密码',
      data: {
        mail: 'qa@example.com',
        username: `qa${suffix}`,
        password: 'QA-Original123!',
        host: '127.0.0.1',
        port: server.smtpPort,
        sslEnable: false,
        starttlsEnable: false,
      },
    },
    {
      title: 'F03 短信',
      path: '/system/message/sms/channel',
      endpoint: '/admin-api/system/sms/channel',
      label: '备注',
      field: 'remark',
      secretLabel: 'API 账号',
      data: {
        signature: `QA${suffix}`,
        code: 'ALIYUN',
        apiKey: 'qa-api-key',
        apiSecret: 'qa-api-secret',
        status: 0,
        remark: 'before',
      },
    },
    {
      title: 'F04 社交',
      path: '/system/social/client',
      endpoint: '/admin-api/system/social/client',
      label: '应用名',
      field: 'name',
      secretLabel: '密钥 / 私钥',
      data: {
        name: `QA社交${suffix}`,
        socialType: 20,
        userType: 2,
        clientId: `qa${suffix}`,
        clientSecret: 'qa-client-secret',
        status: 0,
      },
    },
  ];
  for (const config of credentials) {
    await test(`${config.title}脱敏编辑不必重填凭据`, async () => {
      let id;
      if (config.title.startsWith('F04')) {
        const existing = await api.request(
          `${config.endpoint}/page?socialType=20&userType=2`,
        );
        assert.equal(existing.body.code, 0);
        assert.ok(
          Array.isArray(existing.body.data.items),
          '社交客户端分页响应缺少 items 数组',
        );
        if (existing.body.data.items.length > 0) {
          id = existing.body.data.items[0].id;
          assert.ok(
            typeof id === 'string' && id.trim().length > 0,
            '已有社交客户端记录缺少有效 id',
          );
        } else {
          id = await create(config.endpoint, config.data);
        }
      } else {
        id = await create(config.endpoint, config.data);
      }
      await goto(config.path);
      await ui.rowButton(id, '修改');
      await settle();
      assert.equal(
        await ui
          .dialog()
          .getByLabel(new RegExp(`${config.secretLabel}$`))
          .inputValue(),
        '',
      );
      const changed = `QA修改${suffix}`;
      await ui.fill(config.label, changed);
      await save(config.endpoint);
      const result = (await api.request(`${config.endpoint}/get?id=${id}`))
        .body;
      assert.equal(result.code, 0);
      assert.equal(result.data[config.field], changed);
      assert.ok(!JSON.stringify(result.data).includes('qa-client-secret'));
    });
  }

  await test('F09 F13 用户导入模板通过浏览器实际保存', async () => {
    await goto('/system/user');
    await ui.main().getByRole('button', { name: '导入', exact: true }).click();
    await verifyDownload(page, server, 'template', () =>
      ui.dialog().getByRole('button', { name: '下载模板', exact: true }).click(),
    );
    await ui.close();
  });
  await test('F10 F17 无效文件拒绝与替换后真实导入', async () => {
    await goto('/system/user');
    const fixtures = await prepareUserImportFixtures(api, {
      scope: 'unattended',
    });
    await ui.main().getByRole('button', { name: '导入', exact: true }).click();
    let requests = 0;
    const count = (request) => {
      if (
        new URL(request.url()).pathname === '/admin-api/system/user/import' &&
        request.method() === 'POST'
      ) {
        requests++;
      }
    };
    page.on('request', count);
    try {
      const input = ui.dialog().locator('input[type="file"]');
      await input.setInputFiles({
        name: 'invalid.txt',
        mimeType: 'text/plain',
        buffer: Buffer.from('invalid'),
      });
      await ui
        .dialog()
        .getByRole('button', { name: '确认导入', exact: true })
        .click();
      await settle();
      assert.equal(requests, 0);
      await input.setInputFiles(fixtures.importFile);
      await input.setInputFiles(fixtures.replacementFile);
      const imported = await ui.responseDuring(
        '/admin-api/system/user/import',
        'POST',
        () =>
          ui
            .dialog()
            .getByRole('button', { name: '确认导入', exact: true })
            .click(),
      );
      assert.deepEqual(imported.createUsernames, [
        fixtures.replacementUsername,
      ]);
      assert.equal(requests, 1);
      assert.ok((await ui.dialog().innerText()).includes('新增 1 个'));
    } finally {
      page.off('request', count);
      await ui.close();
    }
  });

  await test('F11 F18 OAuth 图标上传、编辑留空密钥与重开预览', async () => {
    const endpoint = '/admin-api/system/oauth2/client';
    const id = await create(endpoint, {
      clientId: `qa${suffix}`,
      name: `QA客户端${suffix}`,
      secret: 'QA-Original-Client-Secret-123456789!',
      logo: `${server.origin}/favicon.ico`,
      status: 1,
      userType: 2,
      accessTokenValiditySeconds: 1800,
      refreshTokenValiditySeconds: 2_592_000,
      redirectUris: [`${server.origin}/callback`],
      authorizedGrantTypes: ['authorization_code', 'refresh_token'],
      scopes: [],
      autoApproveScopes: [],
      authorities: [],
      resourceIds: [],
    });
    const logo = { name: 'logo.png', mimeType: 'image/png', buffer: logoBytes };
    await goto('/system/oauth2/client');
    await ui.rowButton(id, '修改');
    await settle();
    assert.equal(
      await ui
        .dialog()
        .getByLabel(/客户端密钥$/)
        .inputValue(),
      '',
    );
    await ui
      .dialog()
      .getByRole('button', { name: '移除', exact: true })
      .click();
    await ui.responseDuring('/admin-api/infra/file/business-upload', 'POST', () =>
      ui.dialog().locator('input[type="file"]').setInputFiles(logo),
    );
    await settle();
    await ui.fill('客户端名称', `QA上传${suffix}`);
    await save(endpoint);
    const record = (await api.request(`${endpoint}/get?id=${id}`)).body.data;
    assert.ok(
      record.logo.startsWith(server.origin) &&
        record.logo.includes('/admin-api/infra/file/'),
    );
    await ui.rowButton(id, '修改');
    await settle();
    assert.ok(await ui.dialog().locator(`img[src="${record.logo}"]`).count());
    await ui.close();
  });

  for (const path of [
    '/infra/job',
    '/infra/mq',
    '/infra/dataSourceConfig',
    '/infra/api-log/access',
    '/infra/api-log/error',
  ]) {
    await test(`F08 F13 ${path} 导出并实际下载 XLSX`, async () => {
      await goto(path);
      await ui
        .main()
        .getByRole('button', { name: '导出', exact: true })
        .click();
      await ui.dialog().waitFor();
      await verifyDownload(page, server, 'xlsx', () =>
        ui.dialog().getByRole('button', { name: /导出/ }).click(),
      );
    });
  }

  await test('F12 MQ 只能选择已部署消费者，主题和重试自动回填', async () => {
    await goto('/infra/mq');
    await ui
      .main()
      .getByRole('button', { name: '新增消息定义', exact: true })
      .click();
    const declarations = (await api.request('/admin-api/infra/mq/consumers'))
      .body.data;
    const selected = declarations[0];
    await ui.select('消费者名称', selected.key);
    assert.equal(
      await ui
        .dialog()
        .getByLabel(/消息主题$/)
        .inputValue(),
      selected.topic,
    );
    await ui.close();
  });

  await test('F14 存储测试成功后遮罩关闭且页面可继续操作', async () => {
    await goto('/infra/file/config');
    const pageRes = await api.request('/admin-api/infra/file/config/page');
    assert.equal(pageRes.body.code, 0);
    const row = pageRes.body.data.items.find((item) => item.master);
    assert.ok(row, '未找到主存储配置');
    await ui.rowButton(row.id, '更多');
    await ui.responseDuring('/admin-api/infra/file/config/test', 'POST', () =>
      page.getByRole('menuitem', { name: '测试', exact: true }).click(),
    );
    await page
      .locator('.el-loading-mask.is-fullscreen')
      .waitFor({ state: 'hidden' });
    await page
      .locator('.el-message')
      .filter({ hasText: '连接测试成功' })
      .first()
      .waitFor();
    await settle();
    await ui
      .main()
      .getByRole('button', { name: '新增文件配置', exact: true })
      .click();
    await ui.dialog().waitFor({ state: 'visible' });
    await ui.close();
    assert.ok(page.url().includes('/infra/file/config'));
  });

  for (const [path, label] of [
    ['/infra/job', '执行日志'],
    ['/infra/mq', '消费日志'],
  ]) {
    await test(`F15 ${label} 点击与刷新直达`, async () => {
      await goto(path);
      await ui.main().getByRole('button', { name: label, exact: true }).click();
      await page.waitForURL((url) => url.hash.split('?')[0] === `#${path}/log`);
      await settle();
      await page.reload();
      await ui.main().waitFor();
      await settle();
      assert.ok((await ui.main().innerText()).includes('日志'));
    });
  }

  await test('F15 代码生成编辑点击与刷新回填', async () => {
    const source = await create('/admin-api/infra/data-source', {
      name: `QA${suffix}`,
      url: `mysql+aiomysql://root@127.0.0.1:${server.mysqlPort}/${server.database}?charset=utf8mb4`,
      status: 1,
      dbType: 'mysql',
      sourceType: 1,
      isDefault: false,
    });
    const imported = await api.request('/admin-api/infra/codegen/create-list', {
      method: 'POST',
      data: { dataSourceConfigId: source, tableNames: ['qa_codegen_record'] },
    });
    assert.equal(imported.body.code, 0);
    const id = imported.body.data[0];
    await goto('/infra/codegen');
    await ui.rowButton(id, '修改');
    await page.waitForURL((url) =>
      url.hash.includes(`/infra/codegen/edit?id=${id}`),
    );
    await settle();
    await page.reload();
    await ui.main().waitFor();
    await settle();
    assert.ok((await ui.main().innerText()).includes('基本信息'));
  });

  await test('D02 作者清理入口、低风险清理与整库清空取消', async () => {
    await goto('/infra/monitor/redis-cache');
    await ui
      .main()
      .getByRole('button', { name: '清空当前库', exact: true })
      .click();
    await ui.confirm({ button: '取消' });
    await ui
      .main()
      .getByRole('button', { name: '清理可重建缓存', exact: true })
      .click();
    await ui.responseDuring(
      '/admin-api/infra/cache/monitor/cleanup-preset',
      'POST',
      () => ui.confirm({ button: '清理' }),
    );
    await ui.waitFullscreenLoadingHidden();
    await settle();
  });

  await test('V05 代码生成 ZIP 通过浏览器实际保存', async () => {
    const response = await api.request('/admin-api/infra/codegen/table/page');
    assert.equal(response.body.code, 0);
    const record = response.body.data.items.find(
      (item) => item.tableName === 'qa_codegen_record',
    );
    assert.ok(record);
    await goto('/infra/codegen');
    await ui.rowButton(record.id, '更多');
    await verifyDownload(page, server, 'zip', () =>
      page.getByRole('menuitem', { name: '生成代码', exact: true }).click(),
    );
  });
}
