import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { updateOAuth2Client } from '../../dushan-frontend/apps/web-ele/src/api/system/oauth2/client';
import { UserTypeEnum } from '../../dushan-frontend/apps/web-ele/src/constants/enums';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import OAuth2ClientForm from '../../dushan-frontend/apps/web-ele/src/views/system/oauth2/client/modules/form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { getSession, signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('#/services/file/ports', () => ({ createFilePorts: () => ({}) }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (dictType: string) => {
      if (dictType === 'common_status') {
        return [
          { label: '开启', value: 1 },
          { label: '关闭', value: 0 },
        ];
      }
      if (dictType === 'user_type') {
        return [
          { label: '会员', value: UserTypeEnum.MEMBER },
          { label: '管理员', value: UserTypeEnum.ADMIN },
          { label: '客户端', value: UserTypeEnum.CLIENT },
        ];
      }
      return [
        { label: '授权码模式', value: 'authorization_code' },
        { label: '刷新令牌', value: 'refresh_token' },
        { label: '密码模式', value: 'password' },
      ];
    },
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('901');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

function buildClientDetail(overrides: Record<string, unknown> = {}) {
  return {
    accessTokenValiditySeconds: 1800,
    additionalInformation: '{"env":"prod"}',
    authorities: ['system:user:query'],
    authorizedGrantTypes: ['authorization_code', 'refresh_token'],
    autoApproveScopes: ['member.read'],
    clientId: 'member-app',
    createTime: '2026-01-01T00:00:00Z',
    credentialRevision: 3,
    description: '会员端客户端',
    id: '101',
    logo: 'https://example.test/logo.png',
    name: '会员中心',
    redirectUris: ['https://example.test/cb'],
    refreshTokenValiditySeconds: 86_400,
    resourceIds: ['res-1'],
    scopes: ['member.read', 'member.write'],
    status: 1,
    userType: UserTypeEnum.MEMBER,
    ...overrides,
  };
}

async function mountDialog() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: OAuth2ClientForm,
  });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { modal };
}

function findDialogButtonByText(label: string) {
  const buttons = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'),
  ];
  const target = buttons.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  return target!;
}

it('OAuth2 编辑取值期间换人，凭据版本未变也不提交', async () => {
  get.mockResolvedValueOnce(buildClientDetail({ credentialRevision: 0 }));
  const original = FormApi.prototype.getValues;
  const getValues = vi.spyOn(FormApi.prototype, 'getValues');
  onTestFinished(() => getValues.mockRestore());
  const { modal } = await mountDialog();
  modal.setData({ id: '101' }).open();
  await vi.dynamicImportSettled();
  await vi.waitFor(() =>
    expect(findDialogButtonByText('确认').disabled).toBe(false),
  );
  const read = Promise.withResolvers<void>();
  getValues.mockClear().mockImplementationOnce(async function (this: FormApi) {
    const data = await original.call(this);
    await read.promise;
    return data;
  });
  const pending = modal.onConfirm();
  await vi.waitFor(() => expect(getValues).toHaveBeenCalled());
  const capture = vi.spyOn(getSession(), 'capture').mockReturnValue({
    generation: 'next',
    token: 'another',
  });
  onTestFinished(() => capture.mockRestore());
  read.resolve();
  await pending;
  await vi.dynamicImportSettled();
  expect(put).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
}, 15000);

it('编辑提交带齐授权集合、绑定主体类型与读取凭据版本（含 0 版本）且留空密钥不下发 secret', async () => {
  for (const revision of [3, 0]) {
    vi.clearAllMocks();
    put.mockResolvedValue(true);
    const detail = buildClientDetail({ credentialRevision: revision });
    get.mockResolvedValueOnce(detail);

    const { modal } = await mountDialog();
    modal.setData({ id: '101' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(findDialogButtonByText('确认').disabled).toBe(false);
    });

    await modal.onConfirm();
    await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));

    const [url, payload] = put.mock.calls[0]!;
    expect(url).toBe('/system/oauth2/client/update');
    expect(payload).toEqual({
      accessTokenValiditySeconds: 1800,
      additionalInformation: '{"env":"prod"}',
      authorities: ['system:user:query'],
      authorizedGrantTypes: ['authorization_code', 'refresh_token'],
      autoApproveScopes: ['member.read'],
      clientId: 'member-app',
      credentialRevision: revision,
      description: '会员端客户端',
      id: '101',
      logo: 'https://example.test/logo.png',
      name: '会员中心',
      redirectUris: ['https://example.test/cb'],
      refreshTokenValiditySeconds: 86_400,
      resourceIds: ['res-1'],
      scopes: ['member.read', 'member.write'],
      status: 1,
      userType: UserTypeEnum.MEMBER,
    });
    expect('secret' in payload).toBe(false);
  }
});

it('显式清空全部授权集合时提交空数组与读取版本，后端可空数组列 null 回填为显式空数组', async () => {
  get.mockResolvedValueOnce(
    buildClientDetail({
      authorities: null,
      autoApproveScopes: null,
      credentialRevision: 4,
      resourceIds: null,
      scopes: ['member.read'],
    }),
  );

  let overrideValues: Record<string, unknown> | null = null;
  const originalGetValues = FormApi.prototype.getValues;
  const getValuesSpy = vi
    .spyOn(FormApi.prototype, 'getValues')
    .mockImplementation(async function (this: FormApi) {
      if (overrideValues !== null) {
        return overrideValues as never;
      }
      return await originalGetValues.call(this);
    });
  onTestFinished(() => getValuesSpy.mockRestore());

  const { modal } = await mountDialog();
  modal.setData({ id: '101' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  overrideValues = {
    accessTokenValiditySeconds: 1800,
    additionalInformation: null,
    authorities: [],
    authorizedGrantTypes: ['authorization_code'],
    autoApproveScopes: [],
    clientId: 'member-app',
    description: null,
    id: '101',
    logo: 'https://example.test/logo.png',
    name: '会员中心',
    redirectUris: ['https://example.test/cb'],
    refreshTokenValiditySeconds: 86_400,
    resourceIds: [],
    scopes: [],
    secret: '',
    status: 1,
    userType: UserTypeEnum.MEMBER,
  };

  await modal.onConfirm();
  await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith(
    '/system/oauth2/client/update',
    expect.objectContaining({
      authorities: [],
      autoApproveScopes: [],
      credentialRevision: 4,
      id: '101',
      resourceIds: [],
      scopes: [],
      userType: UserTypeEnum.MEMBER,
    }),
    { __session: signedInSession },
  );
});

it.each([
  { label: '缺少 credentialRevision', override: { credentialRevision: undefined } },
  { label: 'credentialRevision 为负数', override: { credentialRevision: -1 } },
  { label: 'credentialRevision 为字符串', override: { credentialRevision: '3' } },
  { label: '缺少 userType', override: { userType: undefined } },
  { label: 'userType 为 null', override: { userType: null } },
  { label: 'userType 非法枚举值', override: { userType: 99 } },
  { label: '缺少 scopes', override: { scopes: undefined } },
  { label: '缺少 autoApproveScopes 键', omitKey: 'autoApproveScopes' },
  { label: '缺少 authorities 键', omitKey: 'authorities' },
  { label: '缺少 resourceIds 键', omitKey: 'resourceIds' },
])('详情响应 $label 时禁止保存且零提交', async ({ omitKey, override }) => {
  const errorSpy = vi
    .spyOn(ElMessage, 'error')
    .mockImplementation(() => ({ close: vi.fn() }) as never);
  onTestFinished(() => errorSpy.mockRestore());

  const detail = buildClientDetail(override);
  if (omitKey !== undefined) {
    delete detail[omitKey];
  }
  get.mockResolvedValueOnce(detail);

  const { modal } = await mountDialog();
  modal.setData({ id: '101' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);

  await modal.onConfirm();
  await nextTick();
  expect(put).not.toHaveBeenCalled();
});

it('表单确认阶段缺失授权集合或主体类型时拒绝提交，不静默回退为空数组或管理员', async () => {
  get.mockResolvedValueOnce(buildClientDetail({ credentialRevision: 5 }));

  const validateSpy = vi
    .spyOn(FormApi.prototype, 'validate')
    .mockResolvedValue({ errors: {}, valid: true });
  let overrideValues: Record<string, unknown> | null = null;
  const originalGetValues = FormApi.prototype.getValues;
  const getValuesSpy = vi
    .spyOn(FormApi.prototype, 'getValues')
    .mockImplementation(async function (this: FormApi) {
      if (overrideValues !== null) {
        return overrideValues as never;
      }
      return await originalGetValues.call(this);
    });
  const errorSpy = vi
    .spyOn(ElMessage, 'error')
    .mockImplementation(() => ({ close: vi.fn() }) as never);
  onTestFinished(() => {
    validateSpy.mockRestore();
    getValuesSpy.mockRestore();
    errorSpy.mockRestore();
  });

  const { modal } = await mountDialog();
  modal.setData({ id: '101' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  overrideValues = {
    ...buildClientDetail(),
    scopes: undefined,
    userType: undefined,
  };
  await modal.onConfirm();
  await nextTick();
  expect(errorSpy).toHaveBeenCalled();
  expect(put).not.toHaveBeenCalled();
});

it('更新遇到 409 版本冲突后锁定保存按钮并阻止旧页再次提交', async () => {
  get.mockResolvedValueOnce(buildClientDetail({ credentialRevision: 7 }));
  put.mockRejectedValueOnce(
    new BusinessError(
      {
        code: 409,
        data: null,
        error: null,
        message: 'OAuth2 客户端配置已变更，请刷新后重试',
      },
      {},
    ),
  );

  const { modal } = await mountDialog();
  modal.setData({ id: '101' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  await modal.onConfirm();
  await vi.waitFor(() => {
    expect(put).toHaveBeenCalledTimes(1);
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);

  await modal.onConfirm();
  await nextTick();
  expect(put).toHaveBeenCalledTimes(1);
});

it('updateOAuth2Client 客户端契约拒绝缺少版本、主体类型或授权集合的调用', async () => {
  await expect(
    updateOAuth2Client({
      accessTokenValiditySeconds: 1800,
      authorities: [],
      authorizedGrantTypes: ['authorization_code'],
      autoApproveScopes: [],
      clientId: 'app-1',
      id: '101',
      logo: 'https://example.test/logo.png',
      name: 'App',
      redirectUris: ['https://example.test/cb'],
      refreshTokenValiditySeconds: 3600,
      resourceIds: [],
      scopes: [],
      status: 1,
      userType: UserTypeEnum.ADMIN,
    } as never),
  ).rejects.toThrow(TypeError);
  expect(put).not.toHaveBeenCalled();
});
