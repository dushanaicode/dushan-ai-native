import { createApp, h, nextTick } from 'vue';

import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import UserForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({
  anonymousClient: { get: async () => ({ maxBytes: 72, minLength: 8 }) },
  requestClient: { get, post, put },
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '男', value: 1 },
      { label: '女', value: 2 },
      { label: '未知', value: 0 },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue([]);
  post.mockResolvedValue('100');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function openCreateUserForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const capturedForms: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const setValuesSpy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!capturedForms.includes(this)) capturedForms.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => setValuesSpy.mockRestore());

  const [Modal, modal] = useVbenModal({ connectedComponent: UserForm });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.setData({}).open();
  await vi.dynamicImportSettled();
  await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
  return { formApi: capturedForms[0]!, modal };
}

describe('用户表单账号格式与长度校验', () => {
  it.each([
    {
      desc: '含下划线',
      expected: '用户账号由数字、字母组成',
      value: 'e2ep1_bad_name',
    },
    {
      desc: '含中文字符',
      expected: '用户账号由数字、字母组成',
      value: '测试账号01',
    },
    {
      desc: '过短（少于 4 位）',
      expected: '用户账号长度为 4–30 位',
      value: 'abc',
    },
    {
      desc: '过长（超过 30 位）',
      expected: '用户账号长度为 4–30 位',
      value: 'a'.repeat(31),
    },
    {
      desc: '空字符串',
      expected: '请输入用户账号',
      value: '',
    },
  ])('用户账号$desc时给出中文提示并阻止提交', async ({ expected, value }) => {
    const { formApi, modal } = await openCreateUserForm();
    await formApi.setValues({
      nickname: '测试用户',
      password: 'ValidPassword1',
      username: value,
    });
    await nextTick();

    const result = await formApi.validate();
    expect(result.valid).toBe(false);
    expect(result.errors.username).toBe(expected);

    await modal.onConfirm();
    expect(post).not.toHaveBeenCalled();
  });

  it('用户账号未填写时给出中文必填提示', async () => {
    const { formApi } = await openCreateUserForm();
    const result = await formApi.validate();
    expect(result.valid).toBe(false);
    expect(result.errors.username).toBe('请输入用户账号');
  });

  it('用户账号为 4–30 位字母数字时通过校验并提交创建请求', async () => {
    const { formApi, modal } = await openCreateUserForm();
    for (const validName of ['abcd', 'User2026', 'a'.repeat(30)]) {
      await formApi.setValues({
        nickname: '合规用户',
        password: 'ValidPassword1',
        username: validName,
      });
      await nextTick();
      const result = await formApi.validate();
      expect(result.valid, validName).toBe(true);
      expect(result.errors.username, validName).toBeUndefined();
    }

    await formApi.setValues({
      nickname: '合规用户',
      password: 'ValidPassword1',
      username: 'User2026',
    });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith(
        '/system/user/create',
        expect.objectContaining({
          nickname: '合规用户',
          username: 'User2026',
        }),
        { __session: signedInSession },
      ),
    );
  });
});
