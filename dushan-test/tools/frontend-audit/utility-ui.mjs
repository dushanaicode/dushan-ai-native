import { join } from 'node:path';

import { verifyDownload } from './downloads.mjs';
import { capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runUtilityUi(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  const loadedState = await api.readRunState('infra-state.json');
  const state = Object.fromEntries(
    Object.entries(loadedState).filter(([key]) => key !== '_meta'),
  );
  await test('存储配置：菜单中测试读写与查看结果', async () => {
    await goto('/infra/file/config');
    await ui.rowButton(state.fileConfig.id, '更多');
    await ui.responseDuring('/admin-api/infra/file/config/test', 'POST', () =>
      page.getByRole('menuitem', { name: '测试', exact: true }).click(),
    );
    await page
      .locator('.el-loading-mask.is-fullscreen')
      .waitFor({ state: 'hidden' });
    const toast = page
      .locator('.el-message')
      .filter({ hasText: '连接测试成功' })
      .first();
    await toast.waitFor();
    await capturePageEvidence(page, join(output, 'storage-test'));
    await settle();
  });
  await test('存储配置：切换主配置并还原', async () => {
    await goto('/infra/file/config');
    for (const id of [state.fileConfig.id, '10300000040001']) {
      await ui.rowButton(id, '更多');
      await page
        .getByRole('menuitem', { name: '设为主配置', exact: true })
        .click();
      await ui.responseDuring(
        '/admin-api/infra/file/config/update-master',
        'PUT',
        () => ui.popconfirm(),
      );
      await ui.waitFullscreenLoadingHidden();
      await settle();
      assert.equal(
        (await api.request(`/admin-api/infra/file/config/get?id=${id}`)).body
          .data.master,
        true,
      );
    }
  });
  await test('任务状态：逐次等待确认完成并验证持久化', async () => {
    await goto('/infra/job');
    const jobs = (
      await api.request('/admin-api/infra/job/page?page=1&pageSize=20')
    ).body.data.items;
    const job = jobs.find((item) => item.handlerName === 'infra.job.log.clean');
    assert.ok(job, '未找到日志清理定时任务 infra.job.log.clean');
    const expected = job.status === 1 ? [2, 1] : [1, 2, 1];
    const toggle = ui.rows(job.id).locator('.el-switch').last();
    for (const status of expected) {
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
      assert.equal(reqUrl.searchParams.get('id'), job.id);
      assert.equal(Number(reqUrl.searchParams.get('status')), status);
      const rawBody = await response.text();
      assert.ok(
        rawBody.trim().length > 0,
        'PUT /admin-api/infra/job/update-status 返回空响应体',
      );
      assert.equal(JSON.parse(rawBody).code, 0, rawBody);
      await ui.waitSwitchReady(toggle);
      await settle();
      assert.equal(
        (await api.request(`/admin-api/infra/job/get?id=${job.id}`)).body.data
          .status,
        status,
      );
    }
    state.job = { id: job.id, record: job };
    await api.writeRunState('infra-state.json', state);
  });
  if (state.job) {
    await test('任务：立即执行并查询实际日志', async () => {
      await goto('/infra/job');
      await ui.rowButton(state.job.id, '更多');
      await page
        .getByRole('menuitem', { name: '执行一次', exact: true })
        .click();
      await ui.responseDuring('/admin-api/infra/job/trigger', 'PUT', () =>
        ui.popconfirm(),
      );
      await ui.waitFullscreenLoadingHidden();
      await settle();
      await ui.rowButton(state.job.id, '更多');
      await page
        .getByRole('menuitem', { name: '执行日志', exact: true })
        .click();
      await settle();
      await capturePageEvidence(page, join(output, 'job-log'));
      const logs = await api.request(
        `/admin-api/infra/job/log/page?page=1&pageSize=20&jobId=${state.job.id}`,
      );
      assert.equal(logs.body.code, 0);
      assert(logs.body.data.total > 0, '立即执行后未产生任务日志');
    });
  }
  await test('代码生成：编辑向导保存', async () => {
    await goto('/infra/codegen');
    await ui.rowButton(state.codegen.id, '修改');
    await ui
      .main()
      .getByRole('textbox', { name: '备注', exact: true })
      .fill('完整浏览器验收');
    await ui
      .main()
      .getByRole('button', { name: '下一步', exact: true })
      .click();
    await ui
      .main()
      .getByRole('button', { name: '下一步', exact: true })
      .click();
    await ui.responseDuring('/admin-api/infra/codegen/update', 'PUT', () =>
      ui.main().getByRole('button', { name: '保存', exact: true }).click(),
    );
    await settle();
  });
  await test('代码生成：ZIP 下载与同步结构', async () => {
    await goto('/infra/codegen');
    await ui.rowButton(state.codegen.id, '更多');
    await verifyDownload(page, api.server, 'zip', () =>
      page.getByRole('menuitem', { name: '生成代码', exact: true }).click(),
    );
    await ui.rowButton(state.codegen.id, '更多');
    await page.getByRole('menuitem', { name: '同步', exact: true }).click();
    await ui.responseDuring(
      '/admin-api/infra/codegen/sync-from-db',
      'PUT',
      () => ui.popconfirm(),
    );
  });
  await test('表单构建：导入 JSON、预览与生成 Vue 文件', async () => {
    await goto('/infra/build');
    await ui
      .main()
      .getByRole('button', { name: '导入 JSON', exact: true })
      .click();
    await ui
      .dialog()
      .getByRole('textbox')
      .fill(
        JSON.stringify([
          {
            type: 'input',
            field: 'qaName',
            title: 'QA姓名',
            value: '测试用户',
            props: { placeholder: '请输入姓名' },
            validate: [{ required: true, message: '姓名必填' }],
          },
        ]),
      );
    await ui
      .dialog()
      .getByRole('button', { name: '导入', exact: true })
      .click();
    await ui.dialog().waitFor({ state: 'hidden' });
    await ui
      .main()
      .getByRole('button', { name: /预览$/ })
      .click();
    await ui.dialog().waitFor();
    assert((await ui.dialog().innerText()).includes('QA姓名'));
    await ui
      .dialog()
      .getByRole('button', { name: /关闭|Close/ })
      .click();
    await ui
      .main()
      .getByRole('button', { name: '生成 Vue 组件', exact: true })
      .click();
    await ui.dialog().waitFor();
    assert((await ui.dialog().locator('code').innerText()).includes('qaName'));
    await ui.close();
  });
  await test('API 文档：实际 Swagger 与 ReDoc 内页', async () => {
    await goto('/infra/docs');
    const frame = page.frameLocator('iframe');
    await frame.locator('.swagger-ui').waitFor({ timeout: 20_000 });
    await frame
      .getByRole('link', { name: '/admin-api/system/user/page', exact: true })
      .first()
      .waitFor({ timeout: 20_000 });
    assert(
      (await frame.locator('body').innerText()).includes(
        '/admin-api/system/user/page',
      ),
    );
    await ui.main().getByText('ReDoc', { exact: true }).click();
    await frame.locator('.redoc-wrap').waitFor({ timeout: 20_000 });
    await frame
      .getByText('System - 用户管理', { exact: false })
      .first()
      .waitFor({ timeout: 20_000 });
    assert((await frame.locator('body').innerText()).includes('用户管理'));
  });
}
