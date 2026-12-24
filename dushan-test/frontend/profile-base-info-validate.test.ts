import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import {
  afterAll,
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import BaseInfo from '#/views/_core/profile/modules/base-info.vue';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const requests = vi.hoisted(() => ({ put: vi.fn() }));

vi.mock('#/api/request', () => ({ requestClient: requests }));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.resetAllMocks();
  requests.put.mockResolvedValue(true);
  vi.spyOn(ElMessage, 'success').mockImplementation(() => ({ close: vi.fn() }));
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountBaseInfo() {
  const profile = {
    address: '原地址',
    bio: '原简介',
    createTime: '',
    email: 'member@example.com',
    id: '1',
    loginDate: '',
    loginIp: '',
    mobile: '13800138000',
    nickname: '测试成员',
    username: 'member',
  };
  const onSuccess = vi.fn();
  const onVueError = vi.fn();
  const onUnhandledRejection = vi.fn();
  window.addEventListener('unhandledrejection', onUnhandledRejection);
  cleanups.push(() =>
    window.removeEventListener('unhandledrejection', onUnhandledRejection),
  );

  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(() => h(BaseInfo, { onSuccess, profile }));
  app.config.errorHandler = onVueError;
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await nextTick();
  return { host, onSuccess, onUnhandledRejection, onVueError };
}

function getFieldInput(host: HTMLElement, label: string) {
  const item = [...host.querySelectorAll('.el-form-item')].find(
    (element) =>
      element.querySelector('.el-form-item__label')?.textContent?.trim() ===
      label,
  )!;
  return { input: item.querySelector<HTMLInputElement>('input')!, item };
}

describe('个人中心基本资料表单校验', () => {
  it('昵称为空校验失败时不产生未处理拒绝且不提交请求，补填后可正常保存', async () => {
    const { host, onSuccess, onUnhandledRejection, onVueError } =
      await mountBaseInfo();
    const { input, item } = getFieldInput(host, 'page.profile.nickname');
    input.value = '';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    const saveButton = [...host.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'page.profile.save',
    )!;
    saveButton.click();

    await vi.waitFor(() =>
      expect(item.querySelector('.el-form-item__error')?.textContent).toContain(
        'page.profile.nicknameRequired',
      ),
    );
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(requests.put).not.toHaveBeenCalled();
    expect(onSuccess).not.toHaveBeenCalled();
    expect(onVueError).not.toHaveBeenCalled();
    expect(onUnhandledRejection).not.toHaveBeenCalled();

    const address = getFieldInput(host, 'page.profile.address').input;
    address.value = '';
    address.dispatchEvent(new Event('input', { bubbles: true }));
    const bio = host.querySelector('textarea')!;
    bio.value = '';
    bio.dispatchEvent(new Event('input', { bubbles: true }));
    input.value = '新昵称';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
    saveButton.click();

    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    expect(requests.put).toHaveBeenCalledExactlyOnceWith(
      '/system/user/profile/update',
      { address: null, bio: null, nickname: '新昵称' },
      { __session: signedInSession },
    );
    expect(onVueError).not.toHaveBeenCalled();
    expect(onUnhandledRejection).not.toHaveBeenCalled();
  });
});
