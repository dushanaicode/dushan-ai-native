import { join } from 'node:path';

import {
  queryMenuIds,
  readRoleMenus,
  restoreRoleMenusSafely,
} from './auth-roles.mjs';
import { apiRecord, atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import { controls } from './ui.mjs';

export default async function runDiagnostics(api) {
  const { page, goto, test, assert, settle, output } = api;
  const ui = controls(page, assert);
  const core = await api.readRunState('core-state.json');
  const accounts = await api.readRunState('accounts-state.json');
  await goto('/system/role');
  await test('用户角色回填：检查雪花 ID 精度', async () => {
    const roles = await api.request(
      `/admin-api/system/permission/list-user-roles?userId=${accounts.user.id}`,
    );
    await atomicWriteJson(
      join(output, 'role-id-response.json'),
      apiRecord('GET', '/admin-api/system/permission/list-user-roles', roles),
    );
    await goto('/system/user');
    await ui.rowButton(accounts.user.id, '更多');
    await page.getByRole('menuitem', { name: '分配角色', exact: true }).click();
    await settle();
    await capturePageEvidence(page, join(output, 'role-refill'));
    assert.equal(roles.body.code, 0);
    assert.equal(roles.body.data.userId, accounts.user.id);
    assert.deepEqual(
      roles.body.data.roleIds,
      [core.role.id],
      '角色 ID 未精确回填',
    );
    assert(
      (await ui.dialog().innerText()).includes(core.role.name),
      '角色名称未正确回填',
    );
    await ui.close();
  });
  await test('角色菜单授权：保存可委派的查询权限并回读、还原', async () => {
    const suffix = Date.now().toString(36).slice(-6);
    const created = await api.request('/admin-api/system/permission/role/create', {
      method: 'POST',
      data: {
        name: `QA诊断角色${suffix}`,
        code: `qa_diag_${suffix}`,
        sort: 1,
        remark: '诊断独占角色',
      },
    });
    assert.equal(created.body.code, 0);
    const roleId = created.body.data;
    assert.ok(
      typeof roleId === 'string' && roleId.trim().length > 0,
      '创建诊断独占角色未返回有效 id',
    );
    try {
      const initial = await readRoleMenus(api, roleId);
      assert.deepEqual(initial.menuIds, [], '新建诊断独占角色应无初始菜单权限');
      const ids = (await queryMenuIds(api, 'system:permission:role:query')).toSorted();
      await goto('/system/role');
      await ui.search('角色名称', `QA诊断角色${suffix}`);
      await settle();
      await ui.rowButton(roleId, '更多');
      await page.getByRole('menuitem', { name: '菜单权限', exact: true }).click();
      await settle();
      await ui.dialog().getByText('全部展开', { exact: true }).click();
      await ui
        .dialog()
        .locator('.el-tree-node__content')
        .filter({ has: page.getByText('角色查询', { exact: true }) })
        .locator('.el-checkbox')
        .click();
      await ui.responseDuring(
        '/admin-api/system/permission/assign-role-menu',
        'POST',
        () =>
          ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
      );
      await ui.dialog().waitFor({ state: 'hidden' });
      const saved = await readRoleMenus(api, roleId);
      assert.deepEqual(saved.menuIds, ids);
      assert.ok(
        saved.authorizationRevision > initial.authorizationRevision,
        '保存角色菜单权限后 authorizationRevision 必须递增',
      );
      await restoreRoleMenusSafely(api, roleId, {
        expectedRevision: saved.authorizationRevision,
        expectedMenuIds: saved.menuIds,
        targetMenuIds: initial.menuIds,
      });
      return { roleId, menuCount: saved.menuIds.length };
    } finally {
      const deleted = await api.request(
        `/admin-api/system/permission/role/delete?id=${roleId}`,
        { method: 'DELETE' },
      );
      assert.equal(deleted.body.code, 0, '删除诊断独占角色失败');
    }
  });
  await test('邮件异步状态：查询发送日志与消费日志', async () => {
    await goto('/system/message/mail/log');
    const mail = await api.request(
      '/admin-api/system/mail/log/page?page=1&pageSize=20',
    );
    const mq = await api.request(
      '/admin-api/infra/mq/log/page?page=1&pageSize=20',
    );
    await atomicWriteJson(join(output, 'mail-delivery-state.json'), {
      mail: apiRecord('GET', '/admin-api/system/mail/log/page', mail),
      mq: apiRecord('GET', '/admin-api/infra/mq/log/page', mq),
    });
    assert.equal(mail.body.code, 0);
    assert.equal(mq.body.code, 0);
    assert.ok(
      Array.isArray(mail.body.data.items) && mail.body.data.items.length > 0,
      '邮件发送日志为空',
    );
    assert.equal(
      mail.body.data.items[0].sendStatus,
      10,
      '接口提示成功后，邮件仍未发送成功',
    );
  });
}
