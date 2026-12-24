import assert from 'node:assert/strict';
import { join } from 'node:path';

import { verifyDownload } from './downloads.mjs';
import { atomicWriteJson } from './evidence.mjs';
import { ensurePageInventory } from './page-inventory.mjs';
import { controls } from './ui.mjs';

// 与菜单组件及各表格工具栏的 auth 声明一一对应。同页的两个表格分别计数。
const exportsByComponent = new Map([
  ['system/user/index', ['system:user:export']],
  ['system/role/index', ['system:permission:role:export']],
  ['system/post/index', ['system:dept:post:export']],
  ['system/dict/index', ['system:dict:export', 'system:dict:export']],
  ['system/mail/account/index', ['system:mail:account:export']],
  ['system/mail/template/index', ['system:mail:template:export']],
  ['system/mail/log/index', ['system:mail:log:export']],
  ['system/sms/template/index', ['system:sms:template:export']],
  ['system/sms/log/index', ['system:sms:log:export']],
  ['system/loginlog/index', ['system:logger:login-log:export']],
  ['system/operatelog/index', ['system:logger:operate-log:export']],
  ['infra/config/index', ['infra:config:type:export', 'infra:config:export']],
  ['infra/job/index', ['infra:job:export']],
  ['infra/mq/index', ['infra:mq:export']],
  ['infra/dataSourceConfig/index', ['infra:data-source:export']],
  ['infra/apiAccessLog/index', ['infra:logger:api-access-log:export']],
  ['infra/apiErrorLog/index', ['infra:logger:api-error-log:export']],
]);

const logExports = [
  ['infra/job/index', '执行日志', 'infra:job:query', 'infra:job:export', '/admin-api/infra/job/log/export-excel'],
  ['infra/mq/index', '消费日志', 'infra:mq:log:query', 'infra:mq:log:export', '/admin-api/infra/mq/log/export-excel'],
];

export function expectedExports(entries, permissions, excluded = []) {
  const granted = new Set(permissions);
  const has = (code) => granted.has('*:*:*') || granted.has(code);
  const targets = [];
  const pages = new Map(entries.map((entry) => [entry.component, entry]));
  for (const [component, codes] of exportsByComponent) {
    const endpoints = codes.flatMap((code, i) => {
      if (!has(code)) return [];
      const api = component === 'system/dict/index'
        ? `system/dict/${i === 0 ? 'type' : 'data'}`
        : code.slice(0, -':export'.length).replaceAll(':', '/');
      return [`/admin-api/${api}/export-excel`];
    });
    const count = endpoints.length;
    const entry = pages.get(component);
    assert.ok(entry || count === 0, `缺少已授权导出页面 ${component}`);
    if (count !== codes.length) {
      excluded.push({ component, count: codes.length - count, reason: 'export-permission' });
    }
    if (entry) targets.push({ entry, count, endpoints });
  }
  for (const [component, label, query, permission, endpoint] of logExports) {
    if (!has(query) || !has(permission)) {
      excluded.push({ component, label, count: 1, reason: has(query) ? 'export-permission' : 'log-query' });
      continue;
    }
    const entry = pages.get(component);
    assert.ok(entry, `缺少已授权日志入口 ${component}`);
    targets.push({ entry, label, endpoints: [endpoint], count: 1 });
  }
  return targets;
}

export default async function runExports(api) {
  const { page, goto, test, assert, output, settle } = api;
  const ui = controls(page, assert);
  const entries = await ensurePageInventory(api);
  await goto('/home');
  const { permissions } = await api.verifyPrincipal();
  assert.ok(Array.isArray(permissions), '缺少已核验主体的权限清单');
  const excluded = [];
  const targets = expectedExports(entries, permissions, excluded);
  const templateRequired = permissions.includes('*:*:*') || permissions.includes('system:user:import');
  const expected = targets.reduce((sum, target) => sum + target.count, 0);
  const downloads = [];
  for (const { entry, count, label, endpoints } of targets) {
    const path = label ? `${entry.path}/log` : entry.path;
    async function openTarget() {
      await goto(entry.path);
      if (label) {
        await ui.main().getByRole('button', { name: label, exact: true }).first().click();
        await page.waitForURL((url) => url.hash.split('?')[0] === `#${path}`);
        await settle();
      }
    }
    await openTarget();
    const buttons = ui.main().getByRole('button', { name: '导出', exact: true });
    async function checkButtons() {
      for (let index = 0; index < count; index++) {
        await buttons.nth(index).waitFor({ state: 'visible', timeout: 8000 });
      }
      assert.equal(await buttons.count(), count, '导出按钮数量与授权不符');
    }
    await checkButtons();
    for (let index = 0; index < count; index++) {
      const name = label ? `${entry.name}${label}` : entry.name;
      await test(`${name}：导出 ${index + 1} 并核验下载文件`, async () => {
        await openTarget();
        await checkButtons();
        await buttons.nth(index).click();
        await ui.dialog().waitFor();
        await settle();
        const endpoint = endpoints[index];
        const result = await verifyDownload(
          page,
          api.server,
          'xlsx',
          () => ui.dialog().getByRole('button', { name: /导出/, exact: false }).click(),
          endpoint,
        );
        downloads.push({ page: path, index: index + 1, endpoint, ...result });
        await atomicWriteJson(join(output, 'downloads.json'), downloads);
        return downloads.at(-1);
      });
    }
  }
  assert.ok(expected > 0, '没有已授权的必测导出目标');
  assert.equal(downloads.length, expected, '未完成全部必测导出');
  let templates = 0;
  if (templateRequired) {
    await test('用户导入：下载 Excel 模板', async () => {
      await goto('/system/user');
      await ui.main().getByRole('button', { name: '导入', exact: true }).click();
      await verifyDownload(page, api.server, 'template', () =>
        ui.dialog().getByRole('button', { name: '下载模板', exact: true }).click(),
      );
      await ui.close();
      templates++;
    });
  }
  assert.equal(templates, Number(templateRequired), '未完成已授权的导入模板下载');
  await atomicWriteJson(join(output, 'export-coverage.json'), {
    expected, verified: downloads.length, excluded, templates,
    templateRequired,
  });
}
