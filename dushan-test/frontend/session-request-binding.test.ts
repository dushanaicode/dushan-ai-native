import { createApp, h, nextTick } from 'vue';

import { initStores } from '@vben/stores';

import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { updateUserProfile } from '#/api/core/profile';
import {
  createDirectory,
  deleteByKey,
  deleteByKeys,
  renameFile,
  uploadBusinessFile,
  uploadFile,
} from '#/api/infra/file';
import {
  broadcastWebSocketMessage,
  sendWebSocketMessageToUser,
} from '#/api/infra/websocket';
import {
  anonymousClient,
  authenticationClient,
  requestClient,
} from '#/api/request';
import { assignRoleMenu } from '#/api/system/role';
import { setupI18n } from '#/locales';
import { realtimePorts } from '#/services/realtime-ports';
import { SessionChangedError } from '#/services/session/coordinator';
import { setupSession } from '#/services/session/runtime';
import AssignMenuForm from '#/views/system/role/modules/assign-menu-form.vue';
import AssignRoleForm from '#/views/system/user/modules/assign-role-form.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

function okResponse(config: any, data: unknown) {
  return {
    config,
    data: { code: 0, data, error: null, message: '' },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  requestClient.instance.defaults.adapter = undefined;
  anonymousClient.instance.defaults.adapter = undefined;
  authenticationClient.instance.defaults.adapter = undefined;
  localStorage.clear();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function createSessionFixture(namespace: string) {
  localStorage.clear();
  const app = createApp({ render: () => null });
  await initStores(app, { namespace });
  const session = setupSession({
    expire: async () => {},
    namespace,
    refresh: async () => {
      throw new Error('unexpected refresh');
    },
  });
  cleanups.push(() => {
    session.dispose();
  });
  return { app, session };
}

describe('会话请求入口身份固定与发送前复核', () => {
  it('真实文件、头像、已读和消息 API 经拦截器拒绝同人旧代，当前代各发送一次', async () => {
    const { session } = await createSessionFixture('interaction-owner');
    const owner = await session.replace({ accessToken: 'old', userId: '7' });
    const current = await session.replace({ accessToken: 'next', userId: '7' });
    const sent: string[] = [];
    requestClient.instance.defaults.adapter = async (config) => {
      sent.push(String(config.url));
      return okResponse(config, true);
    };
    const submit = (scope: typeof owner) => {
      const config = { __session: scope };
      const signal = new AbortController().signal;
      const file = new File(['bytes'], 'a.txt');
      return Promise.allSettled([
        deleteByKey('5', 'a', config),
        deleteByKeys('5', ['a'], config),
        createDirectory({ configId: '5', directoryPath: 'd/' }, config),
        renameFile({ configId: '5', newName: 'b', oldKey: 'a' }, config),
        uploadFile(file, 'private', undefined, '5', config),
        uploadBusinessFile(file, 'form-file', signal, config),
        updateUserProfile({ avatar: 'a' }, config),
        realtimePorts.notifications.read('3', signal, scope),
        realtimePorts.notifications.readAll(signal, scope),
        broadcastWebSocketMessage({ message: 'hello' }, config),
        sendWebSocketMessageToUser(
          { message: 'hello', userId: '3', userType: 2 },
          config,
        ),
      ]);
    };
    for (const result of await submit(owner)) {
      expect(result).toMatchObject({
        reason: expect.any(SessionChangedError),
        status: 'rejected',
      });
    }
    expect(sent).toEqual([]);
    for (const result of await submit(current))
      expect(result.status).toBe('fulfilled');
    expect(sent).toHaveLength(11);
    expect(new Set(sent).size).toBe(11);
  });

  it('同步调用 assignRoleMenu 提交空集合与版本 0 后在同一调用栈换人时直接拒绝且零发包', async () => {
    const { session } = await createSessionFixture('role-menu-sync-pin');
    const calls: Array<{ auth: unknown; menuCount: number; url: unknown }> = [];
    requestClient.instance.defaults.adapter = async (config) => {
      const payload = JSON.parse(String(config.data)) as {
        menuIds: string[];
      };
      calls.push({
        auth: config.headers.Authorization,
        menuCount: payload.menuIds.length,
        url: config.url,
      });
      return okResponse(config, true);
    };

    await session.replace({ accessToken: 'token-user-a', userId: '1' });
    const pending = assignRoleMenu('12', [], 0);
    await session.replace({ accessToken: 'token-user-b', userId: '1' });

    const [outcome] = await Promise.allSettled([pending]);
    expect(outcome).toMatchObject({
      reason: expect.any(SessionChangedError),
      status: 'rejected',
    });
    expect(calls).toEqual([]);
  });

  it('通用请求方法都在同步调用入口固定快照，同调用栈换人后全部零发包', async () => {
    const { session } = await createSessionFixture('generic-methods-pin');
    const sent: string[] = [];
    requestClient.instance.defaults.adapter = async (config) => {
      sent.push(`${String(config.method).toUpperCase()} ${String(config.url)}`);
      return okResponse(config, true);
    };

    await session.replace({ accessToken: 'token-a', userId: '1' });
    const requests = [
      requestClient.get('/system/check-get'),
      requestClient.post('/system/check-post', { a: 1 }),
      requestClient.put('/system/check-put', { a: 1 }),
      requestClient.delete('/system/check-delete'),
      requestClient.request('/system/check-request', { method: 'PATCH' }),
    ];
    await session.replace({ accessToken: 'token-b', userId: '1' });

    const results = await Promise.allSettled(requests);
    for (const result of results) {
      expect(result).toMatchObject({
        reason: expect.any(SessionChangedError),
        status: 'rejected',
      });
    }
    expect(sent).toEqual([]);
  });

  it('绕过调用入口缺少快照或会话无令牌时直接拒绝且零发包，匿名与认证客户端保持独立', async () => {
    const { session } = await createSessionFixture('missing-snapshot-reject');
    const protectedCalls: string[] = [];
    const anonymousCalls: string[] = [];
    const authCalls: string[] = [];

    requestClient.instance.defaults.adapter = async (config) => {
      protectedCalls.push(String(config.url));
      return okResponse(config, true);
    };
    anonymousClient.instance.defaults.adapter = async (config) => {
      anonymousCalls.push(String(config.url));
      return okResponse(config, { ok: true });
    };
    authenticationClient.instance.defaults.adapter = async (config) => {
      authCalls.push(String(config.url));
      return okResponse(config, true);
    };

    await session.replace({ accessToken: 'token-active', userId: '1' });
    await expect(
      requestClient.instance.post('/system/direct-without-snapshot', {
        id: '1',
      }),
    ).rejects.toBeInstanceOf(SessionChangedError);
    expect(protectedCalls).toEqual([]);

    await session.replace(null);
    await expect(
      requestClient.post('/system/protected-when-logged-out', { id: '1' }),
    ).rejects.toBeInstanceOf(SessionChangedError);
    expect(protectedCalls).toEqual([]);

    await expect(
      anonymousClient.get('/system/auth/password-policy'),
    ).resolves.toEqual({ ok: true });
    await expect(
      authenticationClient.post('/system/auth/logout'),
    ).resolves.toBe(true);
    expect(anonymousCalls).toEqual(['/system/auth/password-policy']);
    expect(authCalls).toEqual(['/system/auth/logout']);
  });

  it.each([
    ['菜单', '校验中'],
    ['菜单', '确认前'],
    ['用户角色', '校验中'],
    ['用户角色', '取值中同人重登'],
    ['用户角色', '校验中关闭弹窗'],
    ['用户角色', '保持登录'],
  ])('%s授权在%s时只允许原会话提交', async (kind, phase) => {
    localStorage.clear();
    await initComponentAdapter();
    await initSetupVbenForm();

    const onSuccess = vi.fn();
    const [Modal, modal] = useVbenModal({
      connectedComponent: kind === '菜单' ? AssignMenuForm : AssignRoleForm,
    });
    const app = createApp({
      render: () => h(Modal, { onSuccess }),
    });
    app.directive('loading', {});
    await setupI18n(app);
    await initStores(app, { namespace: 'assign-menu-form-pin' });
    const session = setupSession({
      expire: async () => {},
      namespace: 'assign-menu-form-pin',
      refresh: async () => {
        throw new Error('unexpected refresh');
      },
    });
    await session.replace({ accessToken: 'token-operator-a', userId: '1' });

    const sentWrites: Array<{ auth: unknown; data: unknown; url: unknown }> =
      [];
    requestClient.instance.defaults.adapter = async (config) => {
      if (config.url === '/system/permission/menu/simple-list') {
        return okResponse(config, [
          {
            delegatable: true,
            id: '1',
            kind: 'group',
            name: '系统管理',
            parentId: '0',
          },
        ]);
      }
      if (config.url === '/system/permission/list-role-menus') {
        return okResponse(config, {
          authorizationRevision: 2,
          menuIds: ['1'],
          roleId: '15',
        });
      }
      if (config.url === '/system/permission/role/simple-list') {
        return okResponse(config, []);
      }
      if (config.url === '/system/permission/list-user-roles') {
        return okResponse(config, {
          authorizationRevision: 0,
          roleIds: [],
          userId: '15',
        });
      }
      sentWrites.push({
        data: JSON.parse(String(config.data)),
        auth: config.headers.Authorization,
        url: config.url,
      });
      return okResponse(config, true);
    };

    const getValues = vi.spyOn(FormApi.prototype, 'getValues');
    const validationGate = Promise.withResolvers<{ valid: boolean }>();
    const validateSpy = vi
      .spyOn(FormApi.prototype, 'validate')
      .mockImplementationOnce(() => validationGate.promise as never);

    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
      session.dispose();
    });

    modal.setData({ code: 'operator', id: '15', name: '运营角色' }).open();
    await vi.dynamicImportSettled();

    let confirmBtn!: HTMLButtonElement;
    await vi.waitFor(() => {
      const buttons = [
        ...document.querySelectorAll<HTMLButtonElement>(
          '[role="dialog"] button',
        ),
      ];
      const target = buttons.find((btn) => btn.textContent?.trim() === '确认');
      expect(target).toBeDefined();
      expect(target!.disabled).toBe(false);
      confirmBtn = target!;
    });

    const valuesGate = Promise.withResolvers<{ roleIds: string[] }>();
    if (phase === '取值中同人重登') {
      getValues.mockClear().mockReturnValueOnce(valuesGate.promise);
    }
    if (phase === '确认前')
      await session.replace({ accessToken: 'token-operator-b', userId: '1' });
    confirmBtn.click();
    if (phase !== '确认前') {
      await vi.waitFor(() => expect(validateSpy).toHaveBeenCalledOnce());
    }
    if (phase === '校验中')
      await session.replace({ accessToken: 'token-operator-b', userId: '1' });
    if (phase === '校验中关闭弹窗') {
      await modal.close();
      await nextTick();
    }
    validationGate.resolve({ valid: true });
    if (phase === '取值中同人重登') {
      await vi.waitFor(() => expect(getValues).toHaveBeenCalledOnce());
      await session.replace({ accessToken: 'token-operator-a', userId: '1' });
      valuesGate.resolve({ roleIds: [] });
    }
    if (phase === '保持登录') {
      await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
      expect(sentWrites).toEqual([
        {
          auth: 'Bearer token-operator-a',
          data: { authorizationRevision: 0, roleIds: [], userId: '15' },
          url: '/system/permission/assign-user-role',
        },
      ]);
      return;
    }
    await vi.dynamicImportSettled();
    await nextTick();
    expect(sentWrites).toEqual([]);
    expect(onSuccess).not.toHaveBeenCalled();
  });
});
