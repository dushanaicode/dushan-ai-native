import { join } from 'node:path';

import { atomicWriteJson } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runCacheOnline(api) {
  const { page, goto, test, assert, output, settle } = api;
  const ui = controls(page, assert);
  for (const kind of ['string', 'hash', 'list', 'set', 'zset', 'stream']) {
    await test(`Redis：${kind} 详情和删除测试 key`, async () => {
      await goto('/infra/monitor/redis-cache');
      const name = `qa_browser_${kind}`;
      await ui.main().getByPlaceholder('搜索 key，支持 * 通配符').fill(name);
      await ui
        .main()
        .getByPlaceholder('搜索 key，支持 * 通配符')
        .press('Enter');
      await settle();
      const detail = await ui.responseDuring(
        '/admin-api/infra/cache/monitor/key-detail',
        'GET',
        () => ui.main().getByText(name, { exact: true }).first().click(),
      );
      assert.equal(detail.keyType, kind);
      assert(JSON.stringify(detail.value).includes('QA_'));
      const panel = ui.main().locator('.el-card').filter({ hasText: 'Value' });
      await panel.getByRole('button', { name: '删除', exact: true }).click();
      await ui.responseDuring(
        '/admin-api/infra/cache/monitor/delete-key',
        'DELETE',
        () => ui.confirm({ button: '删除' }),
      );
      await ui.waitFullscreenLoadingHidden();
      await settle();
    });
  }
  const accounts = await api.readRunState('accounts-state.json');
  await test(
    '在线用户：强退隔离测试会话并验证失效',
    async () => {
      await goto('/infra/monitor/online');
      const before = (
        await api.request('/admin-api/infra/online/list?page=1&pageSize=200')
      ).body.data.items;
      const login = await api.request('/admin-api/system/auth/login', {
        method: 'POST',
        auth: false,
        credentials: 'omit',
        data: {
          username: accounts.user.record.username,
          password: 'Qatest123',
        },
      });
      assert.equal(login.body.code, 0);
      assert.equal(login.body.data.userId, accounts.user.id);
      const after = (
        await api.request('/admin-api/infra/online/list?page=1&pageSize=200')
      ).body.data.items;
      const targets = after.filter(
        (row) =>
          row.userName === accounts.user.record.username &&
          !before.some((old) => old.tokenId === row.tokenId),
      );
      assert.equal(targets.length, 1, '本次测试账号应只新增一个会话');
      const [target] = targets;
      assert(target.tokenId);
      assert(target.ipaddr && target.os && target.browser);
      await settle();
      await page.reload();
      await settle();
      await ui.rowButton(target.tokenId, '强退');
      await ui.responseDuring(
        '/admin-api/infra/online/force-logout',
        'DELETE',
        () => ui.popconfirm(),
      );
      const rejected = await api.request(
        '/admin-api/system/auth/get-permission-info',
        {
          auth: false,
          expectedCode: 1_004_004,
          headers: { Authorization: `Bearer ${login.body.data.accessToken}` },
        },
      );
      assert.equal(rejected.body.code, 1_004_004);
      return { code: rejected.body.code, metadataPresent: true };
    },
  );
  await test('子页面路由：代码生成编辑、任务日志、MQ 日志注册情况', async () => {
    await goto('/infra/codegen');
    const routes = await page.evaluate(() => {
      const router =
        document.querySelector('#app').__vue_app__.config.globalProperties
          .$router;
      const allRoutes = router.getRoutes();
      return [
        {
          parentPath: '/infra/codegen',
          suffix: 'edit',
          subPath: '/infra/codegen/edit',
        },
        {
          parentPath: '/infra/job',
          suffix: 'log',
          subPath: '/infra/job/log',
        },
        {
          parentPath: '/infra/mq',
          suffix: 'log',
          subPath: '/infra/mq/log',
        },
      ].map((spec) => {
        const parentRoute = allRoutes.find((r) => r.path === spec.parentPath);
        const parentName =
          parentRoute && typeof parentRoute.name === 'string'
            ? parentRoute.name
            : null;
        const expectedName =
          parentName === null ? null : `${parentName}-${spec.suffix}`;
        const registered =
          expectedName !== null && router.hasRoute(expectedName);
        const resolved = router.resolve(spec.subPath);
        const matched =
          expectedName !== null &&
          resolved.name === expectedName &&
          resolved.matched.length > 0;
        return {
          parentPath: spec.parentPath,
          subPath: spec.subPath,
          expectedName,
          resolvedName: typeof resolved.name === 'string' ? resolved.name : null,
          registered,
          matched,
        };
      });
    });
    await atomicWriteJson(join(output, 'nested-routes.json'), routes);
    assert(
      routes.every(
        (route) =>
          typeof route.expectedName === 'string' &&
          route.expectedName.startsWith('menu-') &&
          route.registered &&
          route.matched,
      ),
      '子路由未按预期注册或匹配',
    );
  });
}
