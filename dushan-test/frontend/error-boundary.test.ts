/* eslint-disable vue/one-component-per-file -- 分别验证独立应用的错误边界。 */
import { createApp, h } from 'vue';

import { AxiosError } from '@vben/request';

import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import {
  installErrorBoundary,
  notifyError,
  takeErrorMessage,
} from '../../dushan-frontend/apps/web-ele/src/api/error-feedback';
import { requestClient } from '../../dushan-frontend/apps/web-ele/src/api/request';

const stubs = vi.hoisted(() => ({ error: vi.fn(), warning: vi.fn() }));
vi.mock('@vben/hooks', () => ({
  useAppConfig: () => ({ apiURL: 'http://testserver/admin-api' }),
}));
vi.mock('@vben/locales', () => ({
  $t: (key: string) =>
    key === 'readonlyDemo.denied' ? '只读演示模式：不能执行修改操作' : key,
}));
vi.mock('element-plus', () => ({ ElMessage: stubs }));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    capture: () => ({ generation: 'boundary', token: 'boundary-token' }),
    assertCurrent: (scope: unknown) => scope,
  }),
}));

const cleanups: Array<() => void> = [];

beforeEach(() => vi.clearAllMocks());
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

function createBusinessError(code = 422, message = '业务校验未通过') {
  return new BusinessError(
    { code, data: null, error: null, message },
    {},
  );
}

function rejectionEvent(reason: unknown) {
  return Object.assign(new Event('unhandledrejection', { cancelable: true }), {
    promise: Promise.resolve(),
    reason,
  });
}

describe('全局错误边界', () => {
  it('unhandledrejection 消费已提示的 BusinessError，未提示的 BusinessError、普通 Error 与网络错误继续传播', () => {
    const app = createApp({ render: () => null });
    const release = installErrorBoundary(app);
    cleanups.push(release);

    const notified = createBusinessError(422, '请求参数不正确');
    notifyError(notified);
    expect(stubs.error).toHaveBeenCalledExactlyOnceWith('请求参数不正确');

    const notifiedEvent = rejectionEvent(notified);
    window.dispatchEvent(notifiedEvent);
    expect(notifiedEvent.defaultPrevented).toBe(true);
    expect(stubs.error).toHaveBeenCalledOnce();

    const taken = createBusinessError(1_002_003_009, '初始密码不能为空');
    expect(takeErrorMessage(taken, '兜底提示')).toBe('初始密码不能为空');
    const takenEvent = rejectionEvent(taken);
    window.dispatchEvent(takenEvent);
    expect(takenEvent.defaultPrevented).toBe(true);
    expect(stubs.error).toHaveBeenCalledOnce();

    const undisplayedBusiness = createBusinessError(422, '尚未提示的业务错');
    const plainError = new Error('程序异常');
    const displayedPlainError = new Error('已提示的程序异常');
    notifyError(displayedPlainError);
    const displayedNetwork = new AxiosError('Network Error', 'ERR_NETWORK');
    notifyError(displayedNetwork, '网络连接失败');

    for (const reason of [
      undisplayedBusiness,
      plainError,
      displayedPlainError,
      displayedNetwork,
    ]) {
      const event = rejectionEvent(reason);
      window.dispatchEvent(event);
      expect(event.defaultPrevented).toBe(false);
    }

    release();
    const afterRelease = rejectionEvent(notified);
    window.dispatchEvent(afterRelease);
    expect(afterRelease.defaultPrevented).toBe(false);
  });

  it('app.config.errorHandler 消费已提示的 BusinessError，其余错误照旧交给原处理器或抛出', () => {
    const appWithPrevious = createApp({ render: () => null });
    const previous = vi.fn();
    appWithPrevious.config.errorHandler = previous;
    cleanups.push(installErrorBoundary(appWithPrevious));
    const handlerWithPrevious = appWithPrevious.config.errorHandler;
    assert(handlerWithPrevious);

    const notified = createBusinessError(422, '已提示业务报错');
    notifyError(notified);
    expect(stubs.error).toHaveBeenCalledOnce();

    handlerWithPrevious(notified, null, 'click');
    expect(previous).not.toHaveBeenCalled();
    expect(stubs.error).toHaveBeenCalledOnce();

    const undisplayedBusiness = createBusinessError(422, '未提示业务报错');
    const plainError = new Error('普通错误');
    const displayedNetwork = new AxiosError('Network Error', 'ERR_NETWORK');
    notifyError(displayedNetwork, '网络连接失败');

    for (const reason of [undisplayedBusiness, plainError, displayedNetwork]) {
      handlerWithPrevious(reason, null, 'click');
      expect(previous).toHaveBeenLastCalledWith(reason, null, 'click');
    }
    expect(previous).toHaveBeenCalledTimes(3);

    const appWithoutPrevious = createApp({ render: () => null });
    cleanups.push(installErrorBoundary(appWithoutPrevious));
    const handlerWithoutPrevious = appWithoutPrevious.config.errorHandler;
    assert(handlerWithoutPrevious);

    expect(() => handlerWithoutPrevious(notified, null, 'click')).not.toThrow();
    expect(() =>
      handlerWithoutPrevious(undisplayedBusiness, null, 'click'),
    ).toThrow(undisplayedBusiness);
    expect(() => handlerWithoutPrevious(plainError, null, 'click')).toThrow(
      plainError,
    );
    expect(() =>
      handlerWithoutPrevious(displayedNetwork, null, 'click'),
    ).toThrow(displayedNetwork);
  });

  it('请求层已提示的 BusinessError 在组件异步事件中不再重复提示或记录系统错误', async () => {
    const success = vi.fn();
    const finalized = vi.fn();
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    const app = createApp({
      render: () =>
        h(
          'button',
          {
            onClick: async () => {
              try {
                await requestClient.post(
                  '/system/user/create',
                  {},
                  {
                    adapter: async (config) => ({
                      config,
                      data: {
                        code: 1_002_003_009,
                        data: null,
                        error: null,
                        message: '初始密码不能为空',
                      },
                      headers: {},
                      status: 200,
                      statusText: 'OK',
                    }),
                  },
                );
                success();
              } finally {
                finalized();
              }
            },
          },
          '确认',
        ),
    });
    cleanups.push(installErrorBoundary(app));
    const host = document.createElement('div');
    app.mount(host);
    cleanups.push(() => app.unmount());

    const button = host.querySelector('button');
    assert(button);
    button.click();

    await vi.waitFor(() => expect(finalized).toHaveBeenCalledOnce());
    expect(success).not.toHaveBeenCalled();
    expect(consoleError).not.toHaveBeenCalled();
    expect(stubs.error).toHaveBeenCalledExactlyOnceWith('初始密码不能为空');
  });
});
