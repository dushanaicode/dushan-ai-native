import { createApp, h, nextTick, ref } from 'vue';

import { RequestClient } from '@vben/request';
import { useAccessStore } from '@vben/stores';
import { createPinia, setActivePinia } from 'pinia';
import {
  afterAll,
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import {
  createMemberSelectPorts,
  createUserSelectPorts,
} from '#/services/user-select/ports';
import { useSimpleLocale } from '../../dushan-frontend/packages/@core/composables/src/use-simple-locale';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import VbenTableAction from '../../dushan-frontend/packages/@core/ui-kit/shadcn-ui/src/components/table-action/table-action.vue';
import LockScreen from '../../dushan-frontend/packages/effects/layouts/src/widgets/lock-screen/lock-screen.vue';
import PreferencesButton from '../../dushan-frontend/packages/effects/layouts/src/widgets/preferences/preferences-button.vue';

const WAIT_TIMEOUT = 3_000;
const TEST_TIMEOUT = 15_000;

function withTimeout<T>(
  promise: Promise<T>,
  label: string,
  ms = WAIT_TIMEOUT,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([
    promise,
    new Promise<never>((_resolve, reject) => {
      timer = setTimeout(() => {
        reject(new Error(`等待超时（${ms}ms）：${label}`));
      }, ms);
    }),
  ]).finally(() => {
    if (timer !== undefined) {
      clearTimeout(timer);
    }
  });
}

const requestMocks = vi.hoisted(() => ({
  get: vi.fn(),
}));

const prefStubControl = vi.hoisted(() => ({
  exposeOpen: true,
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    get: requestMocks.get,
  },
}));
vi.mock('@vben/locales', () => ({
  $t: (key: string) => key,
  loadLocaleMessages: vi.fn(),
  useI18n: () => ({ locale: ref('zh-CN') }),
}));
vi.mock(
  '../../dushan-frontend/packages/effects/layouts/src/widgets/preferences/preferences.vue',
  async () => {
    const { defineComponent: def } = await import('vue');
    return {
      default: def({
        name: 'PreferencesControlStub',
        setup(_props, { expose, slots }) {
          if (prefStubControl.exposeOpen) {
            expose({ open: vi.fn() });
          }
          return () => slots.default?.();
        },
      }),
    };
  },
);

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.clearAllMocks();
  prefStubControl.exposeOpen = true;
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.unstubAllGlobals();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('部门选择器根部门合法空与缺键分离', () => {
  it(
    '显式 parentId 为 null 或 "0" 均视为合法根部门，缺键或空字段报错',
    async () => {
      const ports = createUserSelectPorts();
      const signal = new AbortController().signal;

      requestMocks.get.mockResolvedValueOnce([
        { id: '1', name: '总公司', parentId: null },
        { id: '2', name: '分公司', parentId: '0' },
        { id: '3', name: '研发部', parentId: '1' },
      ]);
      const tree = await withTimeout(
        ports.departments(signal),
        'valid dept tree',
      );
      expect(tree).toEqual([
        {
          children: [{ children: [], label: '研发部', value: '3' }],
          label: '总公司',
          value: '1',
        },
        { children: [], label: '分公司', value: '2' },
      ]);

      // 缺少 parentId 键：拒绝，不能静默造根
      requestMocks.get.mockResolvedValueOnce([{ id: '1', name: '缺父键' }]);
      await expect(
        withTimeout(ports.departments(signal), 'missing parentId'),
      ).rejects.toThrow(/组织树/);

      // parentId 为空串：拒绝
      requestMocks.get.mockResolvedValueOnce([
        { id: '1', name: '空父标识', parentId: '' },
      ]);
      await expect(
        withTimeout(ports.departments(signal), 'empty parentId'),
      ).rejects.toThrow(/组织树/);

      // 缺少 id 或 name：拒绝，不能造空键
      requestMocks.get.mockResolvedValueOnce([
        { name: '缺编号', parentId: '0' },
      ]);
      await expect(
        withTimeout(ports.departments(signal), 'missing id'),
      ).rejects.toThrow(/组织树/);

      requestMocks.get.mockResolvedValueOnce([{ id: '1', parentId: '0' }]);
      await expect(
        withTimeout(ports.departments(signal), 'missing name'),
      ).rejects.toThrow(/组织树/);

      // 重复编号或循环引用：拒绝
      requestMocks.get.mockResolvedValueOnce([
        { id: '1', name: '部门A', parentId: '2' },
        { id: '2', name: '部门B', parentId: '1' },
      ]);
      await expect(
        withTimeout(ports.departments(signal), 'cycle parentId'),
      ).rejects.toThrow(/组织树/);
    },
    TEST_TIMEOUT,
  );

  it(
    '用户与会员选择器分页缺 total 时拒绝，不伪装成空候选',
    async () => {
      const userPorts = createUserSelectPorts();
      const memberPorts = createMemberSelectPorts();
      const signal = new AbortController().signal;

      requestMocks.get.mockResolvedValueOnce({ items: [] });
      await expect(
        withTimeout(
          userPorts.users({ keyword: '', page: 1, pageSize: 10 }, signal),
          'userPorts missing total',
        ),
      ).rejects.toThrow(/分页响应/);

      requestMocks.get.mockResolvedValueOnce({ list: [], total: 0 });
      await expect(
        withTimeout(
          memberPorts.users({ keyword: '', page: 1, pageSize: 10 }, signal),
          'memberPorts legacy list',
        ),
      ).rejects.toThrow(/分页响应/);
    },
    TEST_TIMEOUT,
  );
});

describe('共享表单、表格动作、锁屏、偏好按钮与 SSE 契约守卫', () => {
  it(
    'FormApi 拒绝未就绪 values、未登记 schema、缺失校验 errors 与未初始化 state，保留合法空 schema',
    async () => {
      const missingValuesApi = new FormApi({ schema: [] });
      missingValuesApi.mount(
        { meta: {}, setValues: vi.fn() } as any,
        new Map(),
      );
      await expect(
        withTimeout(missingValuesApi.getRawValues(), 'missing values getRaw'),
      ).rejects.toThrow(/values/);
      await expect(
        withTimeout(
          missingValuesApi.setValues({ a: 1 }, true),
          'missing values setValues',
        ),
      ).rejects.toThrow(/values/);

      const missingSchemaApi = new FormApi();
      missingSchemaApi.state = { schema: undefined };
      missingSchemaApi.mount(
        { meta: {}, setValues: vi.fn(), values: {} } as any,
        new Map(),
      );
      await expect(
        withTimeout(
          missingSchemaApi.setValues({ a: 1 }, true),
          'missing schema',
        ),
      ).rejects.toThrow(/schema/);

      // 合法空 schema 仍允许通过过滤分支
      const emptySchemaSetValues = vi.fn();
      const emptySchemaApi = new FormApi({ schema: [] });
      emptySchemaApi.mount(
        { meta: {}, setValues: emptySchemaSetValues, values: {} } as any,
        new Map(),
      );
      await withTimeout(
        emptySchemaApi.setValues({ a: 1 }, true),
        'empty schema',
      );
      expect(emptySchemaSetValues).toHaveBeenCalledWith({}, false);

      // 校验器未返回 errors 时报 TypeError
      const badValidateApi = new FormApi();
      badValidateApi.mount(
        {
          meta: {},
          validate: vi.fn().mockResolvedValue({ valid: true }),
          validateField: vi.fn().mockResolvedValue({ valid: true }),
          values: {},
        } as any,
        new Map(),
      );
      await expect(
        withTimeout(badValidateApi.validate(), 'bad validate'),
      ).rejects.toThrow(TypeError);
      await expect(
        withTimeout(badValidateApi.validateField('name'), 'bad validateField'),
      ).rejects.toThrow(TypeError);

      // state 缺失时报状态错误
      const missingStateApi = new FormApi();
      missingStateApi.mount(
        {
          meta: {},
          validate: vi
            .fn()
            .mockResolvedValue({ errors: { name: 'err' }, valid: false }),
          validateField: vi
            .fn()
            .mockResolvedValue({ errors: ['err'], valid: false }),
          values: {},
        } as any,
        new Map(),
      );
      missingStateApi.state = null;
      await expect(
        withTimeout(missingStateApi.validate(), 'null state validate'),
      ).rejects.toThrow(/state/);
      await expect(
        withTimeout(
          missingStateApi.validateField('name'),
          'null state validateField',
        ),
      ).rejects.toThrow(/state/);
    },
    TEST_TIMEOUT,
  );

  it(
    'VbenTableAction 缺少处理器在配置入口报错，确认框使用当前语言资源而非硬编码英文',
    async () => {
      const errors: unknown[] = [];
      const host = document.createElement('div');
      document.body.append(host);
      const badApp = createApp({
        render: () =>
          h(VbenTableAction, {
            actions: [{ text: '无处理器按钮' }],
          }),
      });
      badApp.config.errorHandler = (err) => errors.push(err);
      badApp.mount(host);
      cleanups.push(() => {
        badApp.unmount();
        host.remove();
      });
      await nextTick();
      expect(errors.length).toBeGreaterThan(0);

      // 确认框默认文案走 useSimpleLocale（zh-CN 为请确认/取消/确认）
      const { setSimpleLocale } = useSimpleLocale();
      setSimpleLocale('zh-CN');
      const confirmHost = document.createElement('div');
      document.body.append(confirmHost);
      const confirmApp = createApp({
        render: () =>
          h(VbenTableAction, {
            actions: [
              {
                popConfirm: { confirm: vi.fn() },
                text: '删除',
              },
            ],
          }),
      });
      confirmApp.mount(confirmHost);
      cleanups.push(() => {
        confirmApp.unmount();
        confirmHost.remove();
      });
      await nextTick();
      confirmHost.querySelector('button')!.click();
      await vi.waitFor(
        () => {
          expect(document.body.textContent).toContain('请确认');
          expect(document.body.textContent).not.toContain('Are you sure?');
        },
        { timeout: WAIT_TIMEOUT },
      );
    },
    TEST_TIMEOUT,
  );

  it(
    '锁屏状态缺少锁屏密码时报错并维持锁定',
    async () => {
      const pinia = createPinia();
      setActivePinia(pinia);
      const accessStore = useAccessStore(pinia);
      accessStore.isLockScreen = true;
      accessStore.lockScreenPassword = undefined;

      const errors: unknown[] = [];
      const app = createApp(LockScreen, { avatar: '' });
      app.config.errorHandler = (err) => errors.push(err);
      app.use(pinia);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      cleanups.push(() => {
        app.unmount();
        host.remove();
      });

      const unlockTrigger = [...host.querySelectorAll('span')].find(
        (node) => node.textContent?.trim() === 'ui.widgets.lockScreen.unlock',
      )?.parentElement!;
      unlockTrigger.click();
      await vi.waitFor(
        () =>
          expect(host.querySelector('input[name="password"]')).not.toBeNull(),
        { timeout: WAIT_TIMEOUT },
      );

      const input = host.querySelector<HTMLInputElement>(
        'input[name="password"]',
      )!;
      input.value = 'any-pass';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await nextTick();

      const submitButton = [...host.querySelectorAll('button')].find(
        (node) => node.textContent?.trim() === 'ui.widgets.lockScreen.entry',
      )!;
      submitButton.click();
      await vi.waitFor(() => expect(errors.length).toBeGreaterThan(0), {
        timeout: WAIT_TIMEOUT,
      });
      expect(accessStore.isLockScreen).toBe(true);
    },
    TEST_TIMEOUT,
  );

  it(
    '偏好按钮点击时抽屉未就绪应明确报错而非静默无响应',
    async () => {
      prefStubControl.exposeOpen = false;
      const errors: unknown[] = [];
      const app = createApp(PreferencesButton);
      app.config.errorHandler = (err) => errors.push(err);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      cleanups.push(() => {
        app.unmount();
        host.remove();
      });
      await nextTick();

      host.querySelector('button')!.click();
      await nextTick();
      expect(errors.length).toBeGreaterThan(0);
      expect(String(errors[0])).toContain('偏好设置');
    },
    TEST_TIMEOUT,
  );

  it(
    'SSE 请求拦截器返回缺少 headers 的配置时立即抛 TypeError',
    async () => {
      const client = new RequestClient({ baseURL: 'https://example.test' });
      client.addRequestInterceptor({
        fulfilled: (config) => {
          const broken = { ...config } as Record<string, unknown>;
          delete broken.headers;
          return broken as any;
        },
      });
      const fetchMock = vi.fn();
      vi.stubGlobal('fetch', fetchMock);

      await expect(
        withTimeout(client.requestSSE('/events'), 'sse missing headers'),
      ).rejects.toThrow(TypeError);
      expect(fetchMock).not.toHaveBeenCalled();
    },
    TEST_TIMEOUT,
  );
});
