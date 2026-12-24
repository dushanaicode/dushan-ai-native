import { join } from 'node:path';

import { atomicWriteJson, capturePageEvidence } from './evidence.mjs';
import {
  assertProbeResponse,
  beginProbe,
  closeActor,
  endProbe,
  observeActor,
} from './recovery.mjs';

export async function queryMenuIds(api, permission) {
  const { body } = await api.request('/admin-api/system/permission/menu/list');
  api.assert.equal(body.code, 0);
  const byId = new Map(body.data.map((menu) => [menu.id, menu]));
  const query = body.data.find((menu) => menu.permission === permission);
  api.assert.ok(query, `缺少查询权限 ${permission}`);
  const ids = [];
  for (let menu = query; menu; menu = byId.get(menu.parentId))
    ids.push(menu.id);
  api.assert.equal(byId.get(ids.at(-1)).parentId, '0');
  return ids;
}

export async function readRoleMenus(api, roleId) {
  const { body } = await api.request(
    `/admin-api/system/permission/list-role-menus?roleId=${roleId}`,
  );
  api.assert.equal(body.code, 0);
  api.assert.equal(body.data.roleId, roleId);
  api.assert.ok(Array.isArray(body.data.menuIds));
  api.assert.equal(Number.isSafeInteger(body.data.authorizationRevision), true);
  return {
    menuIds: body.data.menuIds.toSorted(),
    authorizationRevision: body.data.authorizationRevision,
  };
}

export async function assignRoleMenus(api, roleId, menuIds, expectedRevision) {
  const current = await readRoleMenus(api, roleId);
  if (expectedRevision !== undefined) {
    api.assert.equal(
      current.authorizationRevision,
      expectedRevision,
      `角色 ${roleId} 权限版本不符（期望 ${expectedRevision}，实际 ${current.authorizationRevision}），拒绝盲目覆盖`,
    );
  }
  const sortedTarget = [...new Set(menuIds)].toSorted();
  const { body } = await api.request(
    '/admin-api/system/permission/assign-role-menu',
    {
      method: 'POST',
      data: {
        authorizationRevision: current.authorizationRevision,
        menuIds: sortedTarget,
        roleId,
      },
    },
  );
  api.assert.equal(body.code, 0);
  api.assert.equal(body.data, true);
  const after = await readRoleMenus(api, roleId);
  api.assert.deepEqual(after.menuIds, sortedTarget);
  return after;
}

export async function restoreRoleMenusSafely(
  api,
  roleId,
  { expectedRevision, expectedMenuIds, targetMenuIds },
) {
  const current = await readRoleMenus(api, roleId);
  api.assert.equal(
    current.authorizationRevision,
    expectedRevision,
    `角色 ${roleId} 权限版本已发生变化（期望 ${expectedRevision}，实际 ${current.authorizationRevision}），拒绝恢复旧集合覆盖外部变更`,
  );
  api.assert.deepEqual(
    current.menuIds,
    [...new Set(expectedMenuIds)].toSorted(),
    `角色 ${roleId} 当前菜单集合与本测试写入集合不符，拒绝覆盖还原`,
  );
  return assignRoleMenus(api, roleId, targetMenuIds, expectedRevision);
}

export async function checkReadonlyUser(actor, audit, userId, assert) {
  await actor.locator(`#__vben_main_content tr[rowid="${userId}"]`).first()
    .waitFor({ state: 'visible', timeout: 10_000 });
  await audit.check();
  assert.equal(await actor.getByRole('button', { name: '新增用户', exact: true }).count(), 0);
}

const CASE_READONLY = '权限：只读角色隐藏写按钮、本人数据隔离';
const CASE_UPDATE_PASSWORD = '个人密码：修改后用新密码登录';
const CASE_NEW_PASSWORD_LOGIN = '认证：新密码登录有效';

export default async function runAuthRoles(api) {
  const { context, goto, test, assert, output } = api;
  const runReadonly = api.matchesFilter(CASE_READONLY);
  const runUpdatePassword = api.matchesFilter(CASE_UPDATE_PASSWORD);
  const runNewPasswordLogin = api.matchesFilter(CASE_NEW_PASSWORD_LOGIN);

  // 筛选早于准备：无匹配场景时直接返回，不产生任何角色/菜单/用户变更。
  if (!runReadonly && !runUpdatePassword && !runNewPasswordLogin) {
    return;
  }

  await goto('/system/user');
  const suffix = Date.now().toString(36).slice(-6);
  const roleCode = `qa_ro_${suffix}`;
  const roleName = `QA只读独占角色${suffix}`;
  const username = `qaro${suffix}`;
  const initialPassword = 'Qatest123';
  const nextPassword = 'Qatest456!';

  let roleId = null;
  let userId = null;
  let assignedState = null;
  let initialRoleState = null;
  let actorContext = null;
  let audit;
  const cleanupErrors = [];

  try {
    const createdRole = await api.request(
      '/admin-api/system/permission/role/create',
      {
        method: 'POST',
        data: {
          name: roleName,
          code: roleCode,
          sort: 1,
          remark: '只读与数据隔离独占测试角色',
        },
      },
    );
    assert.equal(createdRole.body.code, 0);
    roleId = createdRole.body.data;
    assert.ok(
      typeof roleId === 'string' && roleId.trim().length > 0,
      '创建独占只读测试角色未返回有效 id',
    );

    actorContext = await context
      .browser()
      .newContext({ viewport: { width: 1600, height: 1000 } });
    const actor = await actorContext.newPage();
    actor.setDefaultTimeout(10_000);
    audit = await observeActor(actor, api.routeFor, api.server.origin, () => userId);

    async function login(actorUsername, password) {
      await actor.goto(api.routeUrl('/auth/login'));
      await actor.getByPlaceholder('请输入用户名').fill(actorUsername);
      await actor.getByPlaceholder('密码', { exact: true }).fill(password);
      const [response] = await Promise.all([
        actor.waitForResponse(
          (response) =>
            response.request().method() === 'POST' &&
            new URL(response.url()).pathname === '/admin-api/system/auth/login',
          { timeout: 15_000 },
        ),
        actor.getByRole('button', { name: 'login', exact: true }).click(),
      ]);
      assert.equal(response.status(), 200);
      const body = await response.json();
      assert.equal(body.code, 0);
      assert.equal(body.data.userId, userId);
      const { accessToken } = body.data;
      assert.ok(typeof accessToken === 'string' && accessToken.length > 0);
      await actor.waitForURL((url) => !url.hash.startsWith('#/auth/'));
      await actor.locator('#__vben_main_content').waitFor();
      await audit.check();
    }

    async function actorFetch(path, options, expectedCode = 0) {
      const token = audit.authorization();
      assert.ok(typeof token === 'string' && token.length > 0, '受测会话缺少身份');
      const url = new URL(`/admin-api${path}`, api.server.origin).href;
      const marker = beginProbe('actor-api', options.method, url, expectedCode);
      try {
        const { http, body } = await actor.evaluate(
          async ({ url, token, options, marker }) => {
            const response = await fetch(url, {
              ...options,
              redirect: 'error',
              signal: AbortSignal.timeout(15_000),
              headers: {
                Authorization: token,
                'Content-Type': 'application/json',
                'X-Audit-Probe': marker,
              },
            });
            return { http: response.status, body: await response.json() };
          },
          { url, token, options, marker },
        );
        assertProbeResponse(http, body, expectedCode);
        return body;
      } finally {
        endProbe(marker);
      }
    }

    async function evidence(name) {
      await audit.check();
      await capturePageEvidence(actor, join(output, name));
    }

    const roleBeforeScope = await api.request(
      `/admin-api/system/permission/role/get?id=${roleId}`,
    );
    assert.equal(roleBeforeScope.body.code, 0);
    assert.equal(
      Number.isSafeInteger(roleBeforeScope.body.data.authorizationRevision),
      true,
      '角色详情缺少有效 authorizationRevision',
    );
    const scopeRes = await api.request(
      '/admin-api/system/permission/assign-role-data-scope',
      {
        method: 'POST',
        data: {
          roleId,
          dataScope: 5,
          dataScopeDeptIds: [],
          authorizationRevision: roleBeforeScope.body.data.authorizationRevision,
        },
      },
    );
    assert.equal(scopeRes.body.code, 0);
    const roleDetail = await api.request(
      `/admin-api/system/permission/role/get?id=${roleId}`,
    );
    assert.equal(roleDetail.body.code, 0);
    assert.equal(roleDetail.body.data.code, roleCode);
    assert.equal(roleDetail.body.data.dataScope, 5, '独占角色应仅有本人数据权限');

    initialRoleState = await readRoleMenus(api, roleId);
    const permitted = await queryMenuIds(api, 'system:user:query');
    assignedState = await assignRoleMenus(
      api,
      roleId,
      permitted,
      initialRoleState.authorizationRevision,
    );

    const createdUser = await api.request('/admin-api/system/user/create', {
      method: 'POST',
      data: {
        username,
        nickname: `QA只读用户${suffix}`,
        password: initialPassword,
        sex: 1,
        remark: '只读与改密独占测试用户',
      },
    });
    assert.equal(createdUser.body.code, 0);
    userId = createdUser.body.data;
    assert.ok(
      typeof userId === 'string' && userId.trim().length > 0,
      '创建独占测试用户未返回有效 id',
    );

    const userRolesBefore = await api.request(
      `/admin-api/system/permission/list-user-roles?userId=${userId}`,
    );
    assert.equal(userRolesBefore.body.code, 0);
    const assignRoleRes = await api.request(
      '/admin-api/system/permission/assign-user-role',
      {
        method: 'POST',
        data: {
          userId,
          roleIds: [roleId],
          authorizationRevision: userRolesBefore.body.data.authorizationRevision,
        },
      },
    );
    assert.equal(assignRoleRes.body.code, 0);
    // assign-user-role 会推进全局授权版本号；立刻回读同步基线，避免本脚本自身写入与收尾冲突。
    const afterUserAssign = await readRoleMenus(api, roleId);
    assert.ok(
      afterUserAssign.authorizationRevision >
        assignedState.authorizationRevision,
      'assign-user-role 后全局授权版本应递增',
    );
    assert.deepEqual(
      afterUserAssign.menuIds,
      assignedState.menuIds,
      'assign-user-role 不应改变测试角色的菜单集合',
    );
    assignedState = afterUserAssign;

    let loggedIn = false;
    if (runReadonly) {
      await test(CASE_READONLY, async () => {
        await login(username, initialPassword);
        loggedIn = true;
        const info = await actorFetch('/system/auth/get-permission-info', {
          method: 'GET',
        });
        assert.equal(info.code, 0);
        assert.equal(info.data.user.id, userId);
        assert.deepEqual(info.data.roles, [roleCode]);
        assert.deepEqual(info.data.permissions, ['system:user:query']);
        const [response] = await Promise.all([
          actor.waitForResponse(
            (response) =>
              response.request().method() === 'GET' &&
              new URL(response.url()).pathname ===
                '/admin-api/system/user/page',
            { timeout: 15_000 },
          ),
          actor.goto(api.routeUrl('/system/user')),
        ]);
        assert.equal(response.status(), 200);
        const body = await response.json();
        assert.equal(body.code, 0);
        assert(body.data.items.length > 0);
        assert(body.data.items.every((item) => item.id === userId));
        await checkReadonlyUser(actor, audit, userId, assert);
        const foreign = await actorFetch(
          '/system/user/get?id=10100000010001',
          { method: 'GET' },
        );
        assert.equal(foreign.code, 0);
        assert.equal(foreign.data, null, '只读本人角色读取了其他用户');
        await evidence('readonly-role');
        for (const [action, data] of [
          [
            'assign-role-menu',
            { authorizationRevision: 1, menuIds: permitted, roleId },
          ],
          [
            'assign-role-data-scope',
            { authorizationRevision: 1, dataScope: 5, roleId },
          ],
          [
            'assign-user-role',
            {
              authorizationRevision: 1,
              roleIds: [roleId],
              userId,
            },
          ],
        ]) {
          const denied = await actorFetch(`/system/permission/${action}`, {
            method: 'POST',
            body: JSON.stringify(data),
          }, 1_004_007);
          assert.equal(denied.code, 1_004_007, action);
        }
        await audit.check();
      });
    }

    let passwordUpdated = false;
    if (runUpdatePassword) {
      const passwordResult = await test(CASE_UPDATE_PASSWORD, async () => {
        if (!loggedIn) {
          await login(username, initialPassword);
          loggedIn = true;
        }
        await actor.goto(api.routeUrl('/profile'));
        await actor.getByRole('tab', { name: '修改密码', exact: true }).click();
        await actor.getByPlaceholder('请输入旧密码').fill(initialPassword);
        await actor
          .getByPlaceholder('请输入新密码', { exact: true })
          .fill(nextPassword);
        await actor.getByPlaceholder('请再次输入新密码').fill(nextPassword);
        const [response] = await Promise.all([
          actor.waitForResponse(
            (response) =>
              response.request().method() === 'PUT' &&
              new URL(response.url()).pathname ===
                '/admin-api/system/user/profile/update-password',
            { timeout: 15_000 },
          ),
          actor.getByRole('button', { name: '修改密码', exact: true }).click(),
        ]);
        assert.equal((await response.json()).code, 0);
        passwordUpdated = true;
        assert.equal(
          await actor.evaluate(() =>
            Object.values(localStorage).some((item) =>
              item.includes('Qatest456!'),
            ),
          ),
          false,
        );
        await evidence('password-updated');
      });
      if (passwordResult.status === 'failed')
        await evidence('password-blocked');
    }

    if (runNewPasswordLogin) {
      if (!passwordUpdated) {
        const updated = await api.request(
          '/admin-api/system/user/update-password',
          {
            method: 'PUT',
            data: { id: userId, password: nextPassword },
          },
        );
        assert.equal(updated.body.code, 0);
        // 管理员重置用户密码会推进全局授权版本号，回读同步基线以防收尾误报冲突。
        const afterPasswordReset = await readRoleMenus(api, roleId);
        assert.ok(
          afterPasswordReset.authorizationRevision >
            assignedState.authorizationRevision,
          '管理员重置密码后全局授权版本应递增',
        );
        assert.deepEqual(
          afterPasswordReset.menuIds,
          assignedState.menuIds,
          '管理员重置密码不应改变测试角色的菜单集合',
        );
        assignedState = afterPasswordReset;
      }
      if (loggedIn) {
        await actor.evaluate(() => {
          localStorage.clear();
          sessionStorage.clear();
        });
      }
      await actorContext.clearCookies();
      // 跳离应用文档彻底卸载 Pinia 内存会话，避免同文档 hash 跳转被路由守卫弹回首页。
      await actor.goto('about:blank');
      await test(CASE_NEW_PASSWORD_LOGIN, async () => {
        await login(username, nextPassword);
        await evidence('new-password-login');
      });
    }
  } finally {
    if (roleId !== null && assignedState !== null && initialRoleState !== null) {
      try {
        await restoreRoleMenusSafely(api, roleId, {
          expectedRevision: assignedState.authorizationRevision,
          expectedMenuIds: assignedState.menuIds,
          targetMenuIds: initialRoleState.menuIds,
        });
      } catch {
        cleanupErrors.push('还原角色菜单失败');
      }
    }
    if (userId !== null) {
      try {
        const delUser = await api.request(
          `/admin-api/system/user/delete?id=${userId}`,
          { method: 'DELETE' },
        );
        assert.equal(delUser.body.code, 0, '清理独占测试用户失败');
      } catch {
        cleanupErrors.push('清理独占测试用户失败');
      }
    }
    if (roleId !== null) {
      try {
        const delRole = await api.request(
          `/admin-api/system/permission/role/delete?id=${roleId}`,
          { method: 'DELETE' },
        );
        assert.equal(delRole.body.code, 0, '清理独占测试角色失败');
      } catch {
        cleanupErrors.push('清理独占测试角色失败');
      }
    }
    if (actorContext !== null) {
      await closeActor(actorContext, audit, api.actorFailure);
    }
    if (audit) {
      try {
        await atomicWriteJson(join(output, 'actor-calls.json'), audit.calls);
        await atomicWriteJson(join(output, 'actor-errors.json'), audit.errors);
      } catch {
        cleanupErrors.push('actor-evidence');
      }
    }
    for (const error of cleanupErrors) api.actorFailure(error);
  }
}
