import { createApp } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import SocialClientPage from '../../dushan-frontend/apps/web-ele/src/views/system/social/client/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, gridState } = vi.hoisted(() => ({
  get: vi.fn(),
  gridState: { rows: [] as Record<string, unknown>[] },
}));

vi.mock('#/api/request', () => ({ requestClient: { get } }));
vi.mock('#/adapter/vxe-table', async () => {
  const { defineComponent, h: createVNode } = await import('vue');
  return {
    ACTION_ICON: { ADD: 'add', DELETE: 'delete', EDIT: 'edit' },
    TableAction: () => null,
    useVbenVxeGrid: vi.fn((options: { gridOptions?: { columns?: any[] } }) => {
      const socialCol = options.gridOptions?.columns?.find(
        (col) => col.title === '社交平台',
      );
      const Grid = defineComponent({
        name: 'MockSocialClientGrid',
        setup(_props, { slots }) {
          return () =>
            createVNode(
              'div',
              { class: 'mock-social-client-grid' },
              gridState.rows.map((row) => {
                const slotName = socialCol?.slots?.default;
                const cell =
                  slotName && slots[slotName]
                    ? slots[slotName]!({ row })
                    : [String(socialCol?.field ? row[socialCol.field] : '')];
                return createVNode(
                  'div',
                  { class: 'mock-row', key: String(row.id) },
                  cell,
                );
              }),
            );
        },
      });
      return [Grid, { query: vi.fn() }];
    }),
  };
});
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictData: () => undefined,
    getDictLabel: () => '',
    getDictOptions: () => [],
  }),
}));

const PROVIDERS = [
  {
    codeParameter: 'auth_code',
    mode: 'browser',
    name: '支付宝',
    source: 'ALIPAY',
    type: 10,
  },
  {
    codeParameter: 'code',
    mode: 'browser',
    name: '企业微信',
    source: 'WECHAT_ENTERPRISE',
    type: 30,
  },
  {
    codeParameter: 'code',
    mode: 'browser',
    name: 'GitHub',
    source: 'GITHUB',
    type: 53,
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  gridState.rows = [];
  get.mockImplementation(async (url: string) => {
    if (url === '/system/social/client/types') return PROVIDERS;
    return { items: [], total: 0 };
  });
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('社交客户端列表的社交平台列按渠道接口返回名称展示而非原始英文枚举名', async () => {
  gridState.rows = [
    {
      clientId: 'cli-1',
      id: '1',
      name: '支付宝应用',
      socialType: 10,
      source: 'ALIPAY',
      status: 0,
      userType: 2,
    },
    {
      clientId: 'cli-2',
      id: '2',
      name: '企微应用',
      socialType: 30,
      source: 'WECHAT_ENTERPRISE',
      status: 0,
      userType: 2,
    },
    {
      clientId: 'cli-3',
      id: '3',
      name: 'GitHub 应用',
      socialType: 53,
      source: 'GITHUB',
      status: 0,
      userType: 2,
    },
  ];

  const app = createApp(SocialClientPage);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  await vi.waitFor(() => {
    expect(get).toHaveBeenCalledWith('/system/social/client/types');
    expect(host.textContent).toContain('支付宝');
    expect(host.textContent).toContain('企业微信');
    expect(host.textContent).toContain('GitHub');
  });
  expect(host.textContent).not.toContain('ALIPAY');
  expect(host.textContent).not.toContain('WECHAT_ENTERPRISE');
  expect(host.textContent).not.toContain('GITHUB');
});
