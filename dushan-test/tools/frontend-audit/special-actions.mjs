import { join } from 'node:path';

import { capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runSpecialActions(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  const loadedInfra = await api.readRunState('infra-state.json');
  const infra = Object.fromEntries(
    Object.entries(loadedInfra).filter(([key]) => key !== '_meta'),
  );
  const accounts = await api.readRunState('accounts-state.json');
  const core = await api.readRunState('core-state.json');
  await test('数据源：已保存源测试真实 MySQL 连接', async () => {
    await goto('/infra/dataSourceConfig');
    await ui.rowButton(infra.dataSource.id, '更多');
    await page.getByRole('menuitem', { name: '测试', exact: true }).click();
    await settle();
    assert((await page.locator('body').innerText()).includes('连接成功'));
  });
  await test('存储配置：测试数据库存储可读写', async () => {
    await goto('/infra/file/config');
    await capturePageEvidence(page, join(output, 'storage-actions'));
    await ui.rowButton(infra.fileConfig.id, '更多');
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
  });
  await test('用户：重置隔离测试账号密码', async () => {
    await goto('/system/user');
    await ui.rowButton(accounts.user.id, '更多');
    await page.getByRole('menuitem', { name: '重置密码', exact: true }).click();
    await settle();
    await capturePageEvidence(page, join(output, 'reset-password'));
    const passwords = ui.dialog().locator('input[type="password"]');
    for (const field of await passwords.all()) await field.fill('Qatest123');
    await ui.responseDuring(
      '/admin-api/system/user/update-password',
      'PUT',
      () =>
        ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
    );
    await ui.dialog().waitFor({ state: 'hidden' });
  });
  await test('删除确认：保持显示、取消不删除', async () => {
    await goto('/system/post');
    await ui.rowButton(core.post.id, '删除');
    const pop = page.locator('.el-popconfirm:visible');
    await pop.waitFor({ state: 'visible', timeout: 8000 });
    await page.waitForTimeout(800);
    assert(await pop.isVisible(), '删除气泡确认框未保持显示');
    await ui.popconfirm({ button: '取消' });
    const { body } = await api.request(
      `/admin-api/system/dept/post/get?id=${core.post.id}`,
    );
    assert.equal(body.data.id, core.post.id);
  });
  await test('任务：详情、暂停和恢复', async () => {
    await goto('/infra/job');
    const { body } = await api.request(
      '/admin-api/infra/job/page?page=1&pageSize=20',
    );
    const job = body.data.items.find(
      (item) => item.handlerName === 'infra.job.log.clean',
    );
    assert.ok(job, '未找到日志清理定时任务 infra.job.log.clean');
    const originalStatus = job.status;
    assert.equal(
      originalStatus,
      1,
      `定时任务初始状态应为开启（1），实际为 ${originalStatus}`,
    );
    await ui.rowButton(job.id, '更多');
    await page.getByRole('menuitem', { name: '详情', exact: true }).click();
    await ui.dialog().waitFor();
    await settle();
    assert((await ui.dialog().innerText()).includes(job.handlerName));
    await ui.close();
    const toggle = ui.rows(job.id).locator('.el-switch').last();
    const pausedStatus = 2;
    for (const expectedStatus of [pausedStatus, originalStatus]) {
      await ui.waitSwitchReady(toggle);
      await toggle.click();
      const [response] = await Promise.all([
        page.waitForResponse(
          async (res) => {
            if (
              new URL(res.url()).pathname !==
                '/admin-api/infra/job/update-status' ||
              res.request().method() !== 'PUT'
            ) {
              return false;
            }
            const contentType = res.headers()['content-type'];
            if (
              typeof contentType !== 'string' ||
              !contentType.toLowerCase().includes('application/json')
            ) {
              return true;
            }
            const raw = await res.text();
            if (raw.trim().length === 0) return true;
            const parsed = JSON.parse(raw);
            return parsed.code !== 1_004_003;
          },
          { timeout: 15_000 },
        ),
        ui.confirm(),
      ]);
      const reqUrl = new URL(response.request().url());
      assert.equal(
        reqUrl.searchParams.get('id'),
        job.id,
        `update-status 请求 id 不匹配：${reqUrl.toString()}`,
      );
      assert.equal(
        Number(reqUrl.searchParams.get('status')),
        expectedStatus,
        `update-status 请求 status 应为 ${expectedStatus}，实际为 ${reqUrl.toString()}`,
      );
      const rawBody = await response.text();
      assert.ok(
        rawBody.trim().length > 0,
        'PUT /admin-api/infra/job/update-status 返回空响应体',
      );
      const updateBody = JSON.parse(rawBody);
      assert.equal(
        updateBody.code,
        0,
        `PUT /admin-api/infra/job/update-status 返回失败：${rawBody}`,
      );
      await ui.waitSwitchReady(toggle);
      await settle();
    }
    const after = await api.request(`/admin-api/infra/job/get?id=${job.id}`);
    assert.equal(after.body.code, 0);
    assert.equal(after.body.data.status, originalStatus);
    infra.job = { id: job.id, record: after.body.data };
    await api.writeRunState('infra-state.json', infra);
  });
  await test('任务：触发一次隔离库日志清理并查看执行日志', async () => {
    await goto('/infra/job');
    await ui.rowButton(infra.job.id, '更多');
    await page.getByRole('menuitem', { name: '执行一次', exact: true }).click();
    await ui.responseDuring('/admin-api/infra/job/trigger', 'PUT', () =>
      ui.popconfirm(),
    );
    await ui.waitFullscreenLoadingHidden();
    await settle();
    await ui.rowButton(infra.job.id, '更多');
    await page.getByRole('menuitem', { name: '执行日志', exact: true }).click();
    await settle();
    await capturePageEvidence(page, join(output, 'job-log'));
    assert((await ui.main().innerText()).includes('日志'));
  });
  await test('代码生成：从测试数据库导入表', async () => {
    await goto('/infra/codegen');
    await ui
      .main()
      .getByRole('button', { name: '导入表', exact: true })
      .click();
    await ui.select('数据源', infra.dataSource.record.name);
    await settle();
    await ui
      .dialog()
      .getByRole('textbox', { name: /表名称$/ })
      .fill('qa_codegen_record');
    await ui
      .dialog()
      .getByRole('button', { name: '搜索', exact: true })
      .click();
    await settle();
    await ui
      .dialog()
      .locator('tr[rowid="qa_codegen_record"] .vxe-cell--checkbox')
      .first()
      .click();
    await ui.responseDuring(
      '/admin-api/infra/codegen/create-list',
      'POST',
      () =>
        ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
    );
    await ui.dialog().waitFor({ state: 'hidden' });
    const { body } = await api.request(
      '/admin-api/infra/codegen/table/page?page=1&pageSize=20',
    );
    const record = body.data.items.find(
      (item) => item.tableName === 'qa_codegen_record',
    );
    assert(record);
    infra.codegen = { id: record.id, record };
    await api.writeRunState('infra-state.json', infra);
  });
  if (infra.codegen) {
    await test('代码生成：预览内容', async () => {
      await goto('/infra/codegen');
      await ui.rowButton(infra.codegen.id, '预览');
      await settle();
      await ui.dialog().waitFor();
      await capturePageEvidence(page, join(output, 'codegen-preview'));
      assert((await ui.dialog().innerText()).includes('.py'));
      await ui.close();
    });
  }
}
