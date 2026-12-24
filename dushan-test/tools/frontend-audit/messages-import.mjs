import { basename, join } from 'node:path';

import { atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';
import { prepareUserImportFixtures } from './user-import-fixtures.mjs';

export default async function runMessagesImport(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  const state = await api.readRunState('content-state.json');
  let fixtures = null;
  const ensureFixtures = async () => {
    if (fixtures === null) {
      fixtures = await prepareUserImportFixtures(api, {
        scope: 'messages-import',
      });
    }
    return fixtures;
  };
  for (const [name, fileKey, update, expected] of [
    ['导入新用户', 'importFile', false, '新增 1 个'],
    ['重复导入不覆盖', 'importFile', false, '失败 1 个'],
    ['导入并更新既有用户', 'updateFile', true, '更新 1 个'],
  ]) {
    await test(`用户：${name}`, async () => {
      await goto('/system/user');
      const prepared = await ensureFixtures();
      const targetFile = prepared[fileKey];
      await ui
        .main()
        .getByRole('button', { name: '导入', exact: true })
        .click();
      await ui
        .dialog()
        .locator('input[type="file"]')
        .setInputFiles(targetFile);
      if (update) await ui.dialog().locator('.el-switch').click();
      await ui.responseDuring('/admin-api/system/user/import', 'POST', () =>
        ui
          .dialog()
          .getByRole('button', { name: '确认导入', exact: true })
          .click(),
      );
      await settle();
      await capturePageEvidence(page, join(output, basename(targetFile)));
      assert((await ui.dialog().innerText()).includes(expected));
      await ui
        .dialog()
        .getByRole('button', { name: '关闭', exact: true })
        .click();
      await ui.dialog().waitFor({ state: 'hidden' });
    });
  }
  await test('通知：选择用户、弹窗位置、推送给当前测试管理员', async () => {
    await goto('/system/notification/notice');
    await ui.rowButton(state.notice.id, '更多');
    await page
      .getByRole('menuitem')
      .filter({ hasText: /推送/ })
      .first()
      .click();
    await settle();
    await ui
      .dialog()
      .getByRole('button', { name: '请选择目标用户', exact: true })
      .click();
    await settle();
    const picker = ui.dialog();
    await page.waitForTimeout(400);
    const box = await picker.boundingBox();
    const viewport = page.viewportSize();
    await atomicWriteJson(join(output, 'picker-geometry.json'), { box, viewport });
    assert(
      box.y >= 0 && box.y + box.height <= viewport.height + 2,
      '选择用户弹窗超出视口',
    );
    await picker.getByPlaceholder('输入账号或名称').fill('admin');
    await picker.getByRole('button', { name: '搜索', exact: true }).click();
    await settle();
    await capturePageEvidence(page, join(output, 'user-picker'));
    await picker
      .getByRole('row')
      .filter({ hasText: '管理员' })
      .locator('.el-checkbox')
      .first()
      .click();
    await picker.getByRole('button', { name: '确定', exact: true }).click();
    await ui.responseDuring(
      '/admin-api/system/notification/push-targets',
      'POST',
      () =>
        ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
    );
    await ui.dialog().waitFor({ state: 'hidden' });
  });
  await test('站内信：收到通知、详情和标记已读', async () => {
    await goto('/my-notice-message');
    const title = state.notice.record.title;
    const row = ui.main().locator('tr[rowid]').filter({ hasText: title });
    await row
      .getByRole('button', { name: '已读并查看', exact: true })
      .last()
      .click();
    await ui.dialog().waitFor();
    await settle();
    assert((await ui.dialog().innerText()).includes('浏览器站内信测试内容'));
    await ui.close();
    await ui
      .main()
      .getByRole('button', { name: '全部已读', exact: true })
      .click();
    await ui.responseDuring(
      '/admin-api/system/notification/message/update-all-read',
      'PUT',
      ui.confirm,
    );
    await ui.waitFullscreenLoadingHidden();
    await settle();
    assert.equal(
      (
        await api.request(
          '/admin-api/system/notification/message/get-unread-count',
        )
      ).body.data,
      0,
    );
  });
}
