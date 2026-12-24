import { createApp, defineComponent, h, nextTick } from 'vue';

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

import ProfilePage from '#/views/_core/profile/index.vue';
import BaseInfo from '#/views/_core/profile/modules/base-info.vue';
import ProfileUser from '#/views/_core/profile/modules/profile-user.vue';
import ResetPwd from '#/views/_core/profile/modules/reset-pwd.vue';

vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: stubs.capture }),
}));

const stubs = vi.hoisted(() => ({
  capture: vi.fn(),
  getUserProfile: vi.fn(),
  isMobileWeb: vi.fn(),
  isQrLoginEnabled: vi.fn(),
  loadPasswordPolicy: vi.fn(),
  messageError: vi.fn(),
  messageInfo: vi.fn(),
  messageSuccess: vi.fn(),
  routerPush: vi.fn(),
  updateUserProfile: vi.fn(),
  updateUserProfilePassword: vi.fn(),
}));

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: stubs.routerPush }),
}));
vi.mock('@vben/common-ui', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  return {
    Page: def({
      name: 'MockPage',
      setup(_props, { slots }) {
        return () => create('div', { class: 'mock-page' }, slots.default?.());
      },
    }),
  };
});
vi.mock('#/api/core/profile', () => ({
  getUserProfile: stubs.getUserProfile,
  getUserOnlineDevices: vi.fn(async () => []),
  kickoutOnlineDevice: vi.fn(async () => true),
  updateUserProfile: stubs.updateUserProfile,
  updateUserProfilePassword: stubs.updateUserProfilePassword,
}));
vi.mock('#/api/core/qr-login', () => ({
  isQrLoginEnabled: stubs.isQrLoginEnabled,
}));
vi.mock('#/services/qr-login', () => ({
  isMobileWeb: stubs.isMobileWeb,
}));
vi.mock('#/services/password-policy', () => ({
  checkPasswordLength: () => null,
  loadPasswordPolicy: stubs.loadPasswordPolicy,
  passwordLengthMessage: () => '',
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '男', value: 1 },
      { label: '女', value: 2 },
    ],
  }),
}));
vi.mock('#/services/file/ports', () => ({
  createFilePorts: () => ({}),
}));
vi.mock('#/components', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  return {
    CropperAvatar: def({
      name: 'MockCropperAvatar',
      props: ['value'],
      emits: ['update:value', 'change'],
      setup(_props, { emit }) {
        return () =>
          create('div', { class: 'mock-cropper-avatar' }, [
            create(
              'button',
              {
                class: 'emit-empty-avatar',
                type: 'button',
                onClick: () => {
                  emit('update:value', '');
                  emit('change', { url: '' });
                },
              },
              '空上传',
            ),
            create(
              'button',
              {
                class: 'emit-valid-avatar',
                type: 'button',
                onClick: () => {
                  emit('update:value', 'https://cdn.example.com/new.png');
                  emit('change', { url: 'https://cdn.example.com/new.png' });
                },
              },
              '有效上传',
            ),
          ]);
      },
    }),
  };
});
vi.mock('#/store', () => ({
  useAuthStore: () => ({
    fetchUserInfo: vi.fn(async () => undefined),
    logout: vi.fn(async () => undefined),
  }),
}));
vi.mock('#/locales', () => ({
  $t: (key: string) => key,
}));
vi.mock('#/adapter/form', async () => {
  const { z } =
    await import('../../dushan-frontend/packages/@core/ui-kit/form-ui/src/index.ts');
  return {
    useVbenForm: () => [
      defineComponent({
        name: 'MockVbenForm',
        setup() {
          return () => h('div', { class: 'mock-reset-pwd-form' });
        },
      }),
      { resetForm: vi.fn() },
    ],
    z,
  };
});
vi.mock('#/adapter/vxe-table', () => ({
  useVbenVxeGrid: () => [
    defineComponent({
      name: 'MockOnlineGrid',
      setup() {
        return () => h('div');
      },
    }),
    { reload: vi.fn() },
  ],
}));

const cleanups: Array<() => void> = [];

function mountComponent(component: any, props: Record<string, unknown> = {}) {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(() => h(component, props));
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return host;
}

beforeEach(() => {
  vi.resetAllMocks();
  stubs.isMobileWeb.mockReturnValue(false);
  stubs.isQrLoginEnabled.mockResolvedValue(false);
  stubs.loadPasswordPolicy.mockResolvedValue({ maxBytes: 72, minLength: 8 });
  stubs.capture.mockReturnValue({
    generation: 'shown',
    token: 'current',
    userId: '1',
  });
  stubs.updateUserProfile.mockResolvedValue(true);
  stubs.getUserProfile.mockResolvedValue({
    address: '深圳市',
    bio: '简介',
    createTime: '',
    email: 'member@example.com',
    id: '1',
    loginDate: '',
    loginIp: '127.0.0.1',
    mobile: '13800138000',
    nickname: '测试成员',
    username: 'member',
  });
  vi.spyOn(ElMessage, 'error').mockImplementation(stubs.messageError as any);
  vi.spyOn(ElMessage, 'info').mockImplementation(stubs.messageInfo as any);
  vi.spyOn(ElMessage, 'success').mockImplementation(stubs.messageSuccess as any);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('个人中心找回渠道隔离与失败可见性', () => {
  it('基本资料中手机号与邮箱只读展示且永不随普通资料保存提交，仅提交变动字段', async () => {
    const profile = {
      address: '原地址',
      bio: '原简介',
      createTime: '',
      email: 'member@example.com',
      id: '1',
      loginDate: '',
      loginIp: '',
      mobile: '13800138000',
      nickname: '原昵称',
      sex: 1,
      skills: ['Vue'],
      tags: ['研发'],
      username: 'member',
    };
    const host = mountComponent(BaseInfo, { profile });
    await nextTick();

    const findInput = (label: string) => {
      const item = [...host.querySelectorAll('.el-form-item')].find(
        (el) => el.querySelector('.el-form-item__label')?.textContent?.trim() === label,
      )!;
      return item.querySelector<HTMLInputElement>('input')!;
    };

    expect(findInput('page.profile.mobile').disabled).toBe(true);
    expect(findInput('page.profile.email').disabled).toBe(true);

    const nicknameInput = findInput('page.profile.nickname');
    nicknameInput.value = '新昵称';
    nicknameInput.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    const saveButton = [...host.querySelectorAll('button')].find(
      (btn) => btn.textContent?.trim() === 'page.profile.save',
    )!;
    saveButton.click();

    await vi.waitFor(() => expect(stubs.updateUserProfile).toHaveBeenCalledOnce());
    const payload = stubs.updateUserProfile.mock.calls[0]?.[0] as Record<string, unknown>;
    expect(payload).toEqual({ nickname: '新昵称' });
    expect('mobile' in payload).toBe(false);
    expect('email' in payload).toBe(false);
    expect('address' in payload).toBe(false);
  });

  it('基本资料中性别状态被清空为未定义时不会发出空对象更新请求', async () => {
    const profile = {
      address: '原地址',
      bio: '原简介',
      createTime: '',
      email: 'member@example.com',
      id: '1',
      loginDate: '',
      loginIp: '',
      mobile: '13800138000',
      nickname: '原昵称',
      sex: 1,
      skills: ['Vue'],
      tags: ['研发'],
      username: 'member',
    };
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(BaseInfo, { profile });
    const instance = app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    const setupState = (instance.$ as unknown as { setupState: any }).setupState;
    setupState.formData.sex = undefined;
    await nextTick();

    const saveButton = [...host.querySelectorAll('button')].find(
      (btn) => btn.textContent?.trim() === 'page.profile.save',
    )!;
    saveButton.click();

    await vi.waitFor(() => {
      expect(stubs.messageInfo).toHaveBeenCalledWith('page.profile.noChanges');
    });
    expect(stubs.updateUserProfile).not.toHaveBeenCalled();
  });

  it('基本资料尚未加载时点击保存报错提示且不发起请求', async () => {
    const host = mountComponent(BaseInfo, { profile: undefined });
    await nextTick();

    const saveButton = [...host.querySelectorAll('button')].find(
      (btn) => btn.textContent?.trim() === 'page.profile.save',
    )!;
    saveButton.click();
    await nextTick();

    expect(stubs.updateUserProfile).not.toHaveBeenCalled();
    expect(stubs.messageError).toHaveBeenCalledWith('page.profile.profileUnavailable');
  });

  it('移动端查询扫码能力失败时显式展示可重试状态，不伪装为已关闭', async () => {
    stubs.isMobileWeb.mockReturnValue(true);
    stubs.isQrLoginEnabled
      .mockRejectedValueOnce(new Error('网络不可用'))
      .mockResolvedValueOnce(true);

    const host = mountComponent(ProfilePage);
    await vi.waitFor(() => {
      expect(host.textContent).toContain('page.profile.qrError');
    });

    const retryButton = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('page.profile.retry'),
    );
    expect(retryButton).toBeTruthy();
    retryButton!.click();

    await vi.waitFor(() => {
      expect(host.textContent).toContain('qrLogin.scan');
    });
    expect(stubs.isQrLoginEnabled).toHaveBeenCalledTimes(2);
  });

  it('头像上传结果为空时拒绝提交空资料并报错，有效链接正常提交', async () => {
    const profile = {
      avatar: 'https://cdn.example.com/old.png',
      createTime: '',
      id: '1',
      loginDate: '',
      loginIp: '',
      nickname: '成员',
      username: 'member',
    };
    const host = mountComponent(ProfileUser, { profile });
    await nextTick();

    host.querySelector<HTMLButtonElement>('.emit-empty-avatar')!.click();
    await nextTick();

    expect(stubs.updateUserProfile).not.toHaveBeenCalled();
    expect(stubs.messageError).toHaveBeenCalledWith('page.profile.avatarIncomplete');

    host.querySelector<HTMLButtonElement>('.emit-valid-avatar')!.click();
    await vi.waitFor(() =>
      expect(stubs.updateUserProfile).toHaveBeenCalledExactlyOnceWith(
        { avatar: 'https://cdn.example.com/new.png' },
        { __session: stubs.capture() },
      ),
    );
  });

  it('头像裁剪完成时会话已更换，不能更新后来登录者的资料', async () => {
    const host = mountComponent(ProfileUser, {
      profile: { avatar: '', nickname: '成员' },
    });
    await nextTick();
    stubs.capture.mockReturnValue({
      generation: 'new',
      token: 'other',
      userId: '2',
    });
    host.querySelector<HTMLButtonElement>('.emit-valid-avatar')!.click();
    await nextTick();
    expect(stubs.updateUserProfile).not.toHaveBeenCalled();
  });

  it('修改密码页加载密码策略失败时展示告警与重试按钮，重试成功后清除告警', async () => {
    stubs.loadPasswordPolicy
      .mockRejectedValueOnce(new Error('策略接口 503'))
      .mockResolvedValueOnce({ maxBytes: 72, minLength: 10 });

    const host = mountComponent(ResetPwd);
    await vi.waitFor(() => {
      expect(host.textContent).toContain('page.profile.policyError');
    });

    const retryButton = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('page.profile.retryPolicy'),
    );
    expect(retryButton).toBeTruthy();
    retryButton!.click();

    await vi.waitFor(() => {
      expect(host.textContent).not.toContain('page.profile.policyError');
    });
    expect(stubs.loadPasswordPolicy).toHaveBeenCalledTimes(2);
  });
});
