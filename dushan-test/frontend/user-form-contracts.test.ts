import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import {
  afterAll,
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { takeErrorMessage } from '../../dushan-frontend/apps/web-ele/src/api/error-feedback';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import ConfigDataForm from '../../dushan-frontend/apps/web-ele/src/views/infra/config/modules/data-form.vue';
import ConfigTypeForm from '../../dushan-frontend/apps/web-ele/src/views/infra/config/modules/type-form.vue';
import SourceForm from '../../dushan-frontend/apps/web-ele/src/views/infra/dataSourceConfig/modules/form.vue';
import FileConfigForm from '../../dushan-frontend/apps/web-ele/src/views/infra/fileConfig/modules/form.vue';
import JobForm from '../../dushan-frontend/apps/web-ele/src/views/infra/job/modules/form.vue';
import MqForm from '../../dushan-frontend/apps/web-ele/src/views/infra/mq/modules/form.vue';
import GroupForm from '../../dushan-frontend/apps/web-ele/src/views/member/group/modules/form.vue';
import LevelForm from '../../dushan-frontend/apps/web-ele/src/views/member/level/modules/form.vue';
import ProfileIndexForm from '../../dushan-frontend/apps/web-ele/src/views/member/profile-index/modules/form.vue';
import AnnouncementForm from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/modules/form.vue';
import DeptForm from '../../dushan-frontend/apps/web-ele/src/views/system/dept/modules/form.vue';
import DictDataForm from '../../dushan-frontend/apps/web-ele/src/views/system/dict/modules/data-form.vue';
import DictTypeForm from '../../dushan-frontend/apps/web-ele/src/views/system/dict/modules/type-form.vue';
import MailAccountForm from '../../dushan-frontend/apps/web-ele/src/views/system/mail/account/modules/form.vue';
import MailTemplateForm from '../../dushan-frontend/apps/web-ele/src/views/system/mail/template/modules/form.vue';
import MenuForm from '../../dushan-frontend/apps/web-ele/src/views/system/menu/modules/form.vue';
import NoticeForm from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/modules/form.vue';
import PostForm from '../../dushan-frontend/apps/web-ele/src/views/system/post/modules/form.vue';
import RoleForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/form.vue';
import SmsChannelForm from '../../dushan-frontend/apps/web-ele/src/views/system/sms/channel/modules/form.vue';
import SmsTemplateForm from '../../dushan-frontend/apps/web-ele/src/views/system/sms/template/modules/form.vue';
import { buildDeptTree } from '../../dushan-frontend/apps/web-ele/src/views/system/user/data';
import DeptTree from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/dept-tree.vue';
import UserForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/form.vue';
import ImportForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/import-form.vue';
import ResetPasswordForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/reset-password-form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const stubs = vi.hoisted(() => ({
  get: vi.fn(),
  loadPasswordPolicy: vi.fn(),
  messageError: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  upload: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    download: vi.fn(),
    get: stubs.get,
    post: stubs.post,
    put: stubs.put,
    upload: stubs.upload,
  },
}));
vi.mock('#/services/password-policy', () => ({
  checkPasswordLength: () => null,
  loadPasswordPolicy: stubs.loadPasswordPolicy,
  passwordLengthMessage: () => '',
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string, format: string) => {
      if (type === 'infra_config_module')
        return [{ label: '系统', value: 'system' }];
      if (format === 'boolean')
        return [
          { label: '是', value: true },
          { label: '否', value: false },
        ];
      return [
        { label: '男', value: 1 },
        { label: '女', value: 2 },
        { label: '未知', value: 0 },
      ];
    },
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  stubs.loadPasswordPolicy.mockResolvedValue({ maxBytes: 72, minLength: 8 });
  stubs.get.mockResolvedValue([]);
  stubs.post.mockResolvedValue('100');
  stubs.put.mockResolvedValue(true);
  stubs.upload.mockResolvedValue({
    createUsernames: ['alice'],
    failureUsernames: {},
    updateUsernames: [],
  });
  vi.spyOn(ElMessage, 'error').mockImplementation(stubs.messageError as any);
  vi.spyOn(ElMessage, 'success').mockImplementation(stubs.messageSuccess as any);
  vi.spyOn(ElMessage, 'warning').mockImplementation(stubs.messageWarning as any);
});

afterEach(() => {
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountModal(component: any) {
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

  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({ render: () => h(Modal) });
  app.use(createPinia());
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { capturedForms, host, modal };
}

describe('用户表单差量提交、模式锁定与边界校验', () => {
  it('编辑用户仅改昵称时不重发未变更部门与岗位，避免覆盖他人调岗', async () => {
    const detail = {
      deptId: '100',
      email: 'alice@example.com',
      id: '42',
      mobile: '13800138000',
      nickname: '旧昵称',
      postIds: ['10', '20'],
      remark: '旧备注',
      sex: 1,
      username: 'alice',
    };
    stubs.get.mockImplementation(async (url: string) => {
      if (url.includes('/system/user/get')) return detail;
      if (url.includes('/system/dept/simple-list')) {
        return [{ id: '100', name: '研发部', parentId: '0' }];
      }
      if (url.includes('/system/dept/post/simple-list')) {
        return [
          { id: '10', name: '后端' },
          { id: '20', name: '架构' },
        ];
      }
      return [];
    });

    const { capturedForms, modal } = await mountModal(UserForm);
    modal.setData({ id: '42', username: 'alice' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(async () => {
      expect(capturedForms.length).toBeGreaterThan(0);
      const vals = await capturedForms[0]!.getValues();
      expect(vals.nickname).toBe('旧昵称');
    });

    await capturedForms[0]!.setFieldValue('nickname', '新昵称');
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(stubs.put).toHaveBeenCalledOnce());
    const payload = stubs.put.mock.calls[0]?.[1] as Record<string, unknown>;
    expect(payload).toEqual({
      id: '42',
      nickname: '新昵称',
      username: 'alice',
    });
    expect('deptId' in payload).toBe(false);
    expect('postIds' in payload).toBe(false);
    expect('mobile' in payload).toBe(false);
    expect('email' in payload).toBe(false);
  });

  it('编辑用户主动清空岗位时显式提交空数组，岗位字段意外缺失时阻断保存', async () => {
    const detail = {
      deptId: '100',
      id: '42',
      nickname: '旧昵称',
      postIds: ['10'],
      username: 'alice',
    };
    stubs.get.mockImplementation(async (url: string) => {
      if (url.includes('/system/user/get')) return detail;
      if (url.includes('/system/dept/simple-list')) {
        return [{ id: '100', name: '研发部', parentId: '0' }];
      }
      if (url.includes('/system/dept/post/simple-list')) {
        return [{ id: '10', name: '后端' }];
      }
      return [];
    });

    const { capturedForms, modal } = await mountModal(UserForm);
    modal.setData({ id: '42' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(async () => {
      expect(capturedForms.length).toBeGreaterThan(0);
      const vals = await capturedForms[0]!.getValues();
      expect(vals.postIds).toEqual(['10']);
    });

    // 岗位数组意外缺失（undefined）时必须拒绝提交
    await capturedForms[0]!.setFieldValue('postIds', undefined);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() =>
      expect(stubs.messageError).toHaveBeenCalledWith(
        expect.stringContaining('岗位'),
      ),
    );
    expect(stubs.put).not.toHaveBeenCalled();
    expect(stubs.post).not.toHaveBeenCalled();

    // 显式清空为空数组 [] 时放行并发送 postIds: []
    stubs.messageError.mockClear();
    await capturedForms[0]!.setFieldValue('postIds', []);
    await nextTick();
    await modal.onConfirm();
    await vi.waitFor(() =>
      expect(stubs.put).toHaveBeenCalledExactlyOnceWith(
        '/system/user/update',
        expect.objectContaining({ id: '42', postIds: [] }),
        { __session: signedInSession },
      ),
    );
  });

  it('编辑用户详情加载失败或返回空时保持编辑标题、禁用确认且绝不退化为新建', async () => {
    stubs.get.mockImplementation(async (url: string) => {
      if (url.includes('/system/user/get')) return null;
      return [];
    });

    const { modal } = await mountModal(UserForm);
    modal.setData({ id: '404' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert')?.textContent).toContain('用户不存在');
    });
    const confirmBtn = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
      (btn) => btn.textContent?.trim() === '确认',
    );
    expect(confirmBtn?.disabled).toBe(true);
    expect(document.body.textContent).not.toContain('新增用户');
    const usernameInput = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入用户账号"]',
    );
    expect(usernameInput?.disabled).toBe(true);
    expect(document.querySelector('input[type="password"]')).toBeNull();

    modal.onConfirm();
    await nextTick();
    expect(stubs.post).not.toHaveBeenCalled();
    expect(stubs.put).not.toHaveBeenCalled();
  });

  it('编辑用户详情接口抛出已提示的业务错误时仅展示页内告警，不重复弹出全局提示', async () => {
    const displayedError = new BusinessError(
      { code: 1002003003, data: null, error: null, message: '无权查看该用户' },
      {} as any,
    );
    expect(takeErrorMessage(displayedError, '兜底说明')).toBe('无权查看该用户');
    stubs.get.mockImplementation(async (url: string) => {
      if (url.includes('/system/user/get')) throw displayedError;
      return [];
    });

    const { modal } = await mountModal(UserForm);
    modal.setData({ id: '403' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert')?.textContent).toContain('无权查看该用户');
    });
    expect(stubs.messageError).not.toHaveBeenCalled();
  });

  it('编辑入口缺少有效用户编号时在打开处报错并锁定确认', async () => {
    const { modal } = await mountModal(UserForm);
    modal.setData({ username: 'missing-id' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert')?.textContent).toContain('缺少用户编号');
    });
    const confirmBtn = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
      (btn) => btn.textContent?.trim() === '确认',
    );
    expect(confirmBtn?.disabled).toBe(true);
    const usernameInput = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入用户账号"]',
    );
    expect(usernameInput?.disabled).toBe(true);
    expect(document.querySelector('input[type="password"]')).toBeNull();
    expect(stubs.messageError).toHaveBeenCalledWith(
      expect.stringContaining('缺少用户编号'),
    );
    modal.onConfirm();
    await nextTick();
    expect(stubs.post).not.toHaveBeenCalled();
    expect(stubs.put).not.toHaveBeenCalled();
  });

  it('部门树构建严格校验 parentId、名称、重复编号与孤儿父节点', () => {
    expect(() =>
      buildDeptTree([{ id: '1', name: '研发部' } as any]),
    ).toThrow(/父部门/);
    expect(() =>
      buildDeptTree([{ id: '1', name: '', parentId: '0' }]),
    ).toThrow(/名称/);
    expect(() =>
      buildDeptTree([{ id: '2', name: '子部门', parentId: '999' }]),
    ).toThrow(/不存在的父部门/);
    expect(() =>
      buildDeptTree([
        { id: '1', name: '甲', parentId: '2' },
        { id: '2', name: '乙', parentId: '1' },
      ]),
    ).toThrow(/循环/);

    const valid = buildDeptTree([
      { id: '1', name: '总公司', parentId: '0' },
      { id: '2', name: '研发部', parentId: '1' },
    ]);
    expect(valid).toHaveLength(1);
    expect(valid[0]?.children?.[0]?.name).toBe('研发部');
  });

  it('部门树组件收到缺 parentId 或缺名称数据时报错并支持重试，不再静默挂根或忽略搜索', async () => {
    stubs.get
      .mockResolvedValueOnce([{ id: '1', name: '缺父节点部门' }])
      .mockResolvedValueOnce([{ id: '1', name: '', parentId: '0' }])
      .mockResolvedValueOnce([
        { id: '1', name: '总公司', parentId: '0' },
        { id: '2', name: '研发部', parentId: '1' },
      ]);

    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp({ render: () => h(DeptTree) });
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    await vi.waitFor(() => {
      expect(host.querySelector('.el-alert')?.textContent).toContain(
        '组织树结构错误：部门缺少上级部门标识',
      );
    });
    expect(stubs.get).toHaveBeenCalledTimes(1);

    const retryMissingParentBtn = [...host.querySelectorAll('button')].find(
      (btn) => btn.textContent?.includes('重试'),
    );
    expect(retryMissingParentBtn).toBeTruthy();
    retryMissingParentBtn!.click();

    await vi.waitFor(() => {
      expect(host.querySelector('.el-alert')?.textContent).toContain(
        '组织树结构错误：部门缺少有效名称',
      );
    });
    expect(stubs.get).toHaveBeenCalledTimes(2);

    const retryMissingNameBtn = [...host.querySelectorAll('button')].find(
      (btn) => btn.textContent?.includes('重试'),
    );
    expect(retryMissingNameBtn).toBeTruthy();
    retryMissingNameBtn!.click();

    await vi.waitFor(() => {
      expect(host.querySelector('.el-alert')).toBeNull();
      expect(host.textContent).toContain('总公司');
      expect(host.textContent).toContain('研发部');
    });
    expect(stubs.get).toHaveBeenCalledTimes(3);
  });

  it('重置密码弹窗在密码策略加载失败时提示告警并提供重试', async () => {
    stubs.loadPasswordPolicy
      .mockRejectedValueOnce(new Error('策略超时'))
      .mockResolvedValueOnce({ maxBytes: 72, minLength: 8 });

    const { modal } = await mountModal(ResetPasswordForm);
    modal.setData({ id: '42', username: 'alice' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.body.textContent).toContain('密码策略加载失败');
    });

    const retryBtn = [...document.body.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('重试'),
    );
    expect(retryBtn).toBeTruthy();
    retryBtn!.click();

    await vi.waitFor(() => {
      expect(document.body.textContent).not.toContain('密码策略加载失败');
    });
  });

  it('新建用户弹窗在密码策略加载失败时提示告警并提供重试', async () => {
    stubs.loadPasswordPolicy
      .mockRejectedValueOnce(new Error('新建策略超时'))
      .mockResolvedValueOnce({ maxBytes: 72, minLength: 8 });

    const { modal } = await mountModal(UserForm);
    modal.setData({}).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.body.textContent).toContain('密码策略加载失败');
    });
    const retryBtn = [...document.body.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('重试'),
    );
    expect(retryBtn).toBeTruthy();
    retryBtn!.click();

    await vi.waitFor(() => {
      expect(document.body.textContent).not.toContain('密码策略加载失败');
    });
  });

  it('导入弹窗替换文件缺少新文件时清空旧选择并报错，禁止误上传旧文件', async () => {
    const { modal } = await mountModal(ImportForm);
    modal.open();
    await vi.dynamicImportSettled();
    await nextTick();

    const fileInput = document.querySelector<HTMLInputElement>(
      'input[type="file"]',
    );
    expect(fileInput).not.toBeNull();
    const firstFile = new File(['v1'], 'first.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    Object.defineProperty(fileInput!, 'files', {
      configurable: true,
      value: [firstFile],
    });
    fileInput!.dispatchEvent(new Event('change', { bubbles: true }));
    await nextTick();

    // 触发超限替换但传入空文件列表，应清空旧文件并提示错误
    Object.defineProperty(fileInput!, 'files', {
      configurable: true,
      value: [],
    });
    const uploadVm = (fileInput!.closest('.el-upload') as any)
      ?.__vueParentComponent?.parent;
    expect(uploadVm).toBeTruthy();
    uploadVm.emit('exceed', []);
    await nextTick();

    expect(stubs.messageError).toHaveBeenCalledWith(
      expect.stringContaining('清空原文件'),
    );

    await modal.onConfirm();
    expect(stubs.upload).not.toHaveBeenCalled();
  });
});

describe('编辑表单清空可选字段后的 JSON 提交体', () => {
  const remark = { remark: '旧备注' };
  const description = { description: '说明' };
  const targets = [
    ['/system/dept/post', PostForm, {}, remark],
    [
      '/system/dict/data',
      DictDataForm,
      { dictType: 'demo', label: '状态', value: 'a' },
      {
        ...remark,
        colorType: 'success',
        permission: 'demo:read',
        tagStyle: { color: 'red' },
      },
    ],
    ['/system/dict/type', DictTypeForm, { type: 'demo' }, remark],
    [
      '/system/announcement',
      AnnouncementForm,
      {
        category: 1,
        content: '正文',
        publisher: '发布人',
        status: 0,
        title: '公告',
        visibleScope: 0,
      },
      { expireTime: '2030-05-12 11:00:00', publishTime: '2030-05-11 11:00:00' },
    ],
    [
      '/system/notification',
      NoticeForm,
      {
        channels: ['INTERNAL'],
        content: '正文',
        publisher: '发布人',
        title: '通知',
        type: 1,
        userType: 2,
      },
      { smsTemplateCode: 'old', mailAccountId: '3' },
    ],
    [
      '/system/mail/account',
      MailAccountForm,
      {
        host: 'smtp.example.com',
        mail: 'test@example.com',
        port: 465,
        sslEnable: true,
        starttlsEnable: false,
        username: 'test',
      },
      {},
    ],
    [
      '/system/mail/template',
      MailTemplateForm,
      {
        accountId: '3',
        content: '内容',
        nickname: '测试',
        params: [],
        title: '标题',
      },
      remark,
    ],
    [
      '/system/sms/channel',
      SmsChannelForm,
      { signature: '签名' },
      { ...remark, callbackUrl: 'https://example.com' },
    ],
    [
      '/system/sms/template',
      SmsTemplateForm,
      { apiTemplateId: '123', channelId: '3', content: '内容', type: 1 },
      remark,
    ],
    [
      '/system/dept',
      DeptForm,
      {},
      {
        email: 'office@example.com',
        leaderUserId: '7',
        parentId: '1',
        phone: '13900001111',
      },
    ],
    [
      '/system/permission/role',
      RoleForm,
      { authorizationRevision: 2, dataScope: 1 },
      remark,
    ],
    [
      '/system/permission/menu',
      MenuForm,
      {
        alwaysShow: false,
        dataPermission: false,
        keepAlive: false,
        kind: 'page',
        parentId: '0',
        path: '/test',
        visible: true,
      },
      { component: 'demo/index', componentName: 'Demo' },
    ],
    [
      '/infra/config',
      ConfigDataForm,
      { key: 'demo', typeId: '3', value: '原值', visible: false },
      { ...description, ...remark, inputProps: '{}', inputType: 'select' },
    ],
    ['/infra/config/type', ConfigTypeForm, { module: 'system' }, remark],
    [
      '/infra/data-source',
      SourceForm,
      {
        dbType: 'mysql',
        echo: false,
        isDefault: false,
        maxOverflow: 0,
        poolRecycle: 60,
        poolSize: 2,
        poolTimeout: 30,
        sourceType: 1,
      },
      remark,
    ],
    [
      '/infra/file/config',
      FileConfigForm,
      {
        config: {
          bucket: 'demo',
          domain: 'https://example.com',
          endpoint: 'example.com',
          region: 'test',
        },
        storage: 20,
      },
      remark,
    ],
    [
      '/infra/job',
      JobForm,
      {
        cronExpression: '0 2 * * *',
        handlerName: 'demo.job',
        retryCount: 0,
        retryInterval: 0,
      },
      { handlerParam: '{"a":1}', monitorTimeout: 1000 },
    ],
    [
      '/infra/mq',
      MqForm,
      { consumer: 'demo', enabled: true, retryCount: 1, topic: 'test' },
      description,
    ],
    ['/member/group', GroupForm, {}, remark],
    [
      '/member/level',
      LevelForm,
      { discountPercent: 90, experience: 10, level: 1 },
      {
        backgroundUrl: 'https://example.com/bg',
        icon: 'https://example.com/icon',
      },
    ],
    [
      '/member/profile-index',
      ProfileIndexForm,
      { category: 'base', dataType: 'string', sourceType: 'user' },
      { ...description, sourceConfig: { key: 'test' } },
    ],
  ] as const;

  it.each(targets)(
    '%s 更新时提交显式空值',
    async (path, component, required, optional) => {
      const detail = {
        code: 'demo',
        id: '42',
        name: '示例',
        sort: 1,
        status: 1,
        ...required,
        ...optional,
      };
      stubs.get.mockImplementation(async (url: string) =>
        url.includes('/get') ? detail : [],
      );
      const { capturedForms, modal } = await mountModal(component);
      modal.setData({ id: '42' }).open();
      await vi.dynamicImportSettled();
      await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
      const form = capturedForms[0]!;
      for (const key of Object.keys(optional)) {
        await form.setFieldValue(
          key === 'sourceConfig' ? 'sourceConfigText' : key,
          undefined,
        );
      }
      if (component === FileConfigForm)
        await form.setFieldValue('config.domain', undefined);
      if (component === MenuForm) {
        await form.setFieldValue('icon', undefined);
        await form.setFieldValue('permission', undefined);
      }
      // 此处只测编辑器到 JSON 的提交路径，字段校验由各表单校验用例覆盖。
      vi.spyOn(form, 'validate').mockResolvedValue({ valid: true, errors: {} });
      await nextTick();
      await modal.onConfirm();
      await vi.waitFor(() => expect(stubs.put).toHaveBeenCalledOnce());
      const [url, data] = stubs.put.mock.calls[0]!;
      expect(url).toBe(path + '/update');
      const json = JSON.stringify(data);
      const body = JSON.parse(json);
      expect(body.id).toBe('42');
      for (const key of Object.keys(optional))
        expect(body[key], key).toBeNull();
      if (component === FileConfigForm) expect(body.config.domain).toBeNull();
      if (component === MenuForm)
        expect(body).toMatchObject({ icon: '', permission: '' });
      for (const secret of ['apiKey', 'apiSecret', 'password', 'url'])
        expect(body).not.toHaveProperty(secret);
    },
  );
});
