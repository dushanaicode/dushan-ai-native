import { createApp, h } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { getSocialProviderTypes } from '../../dushan-frontend/apps/web-ele/src/api/system/social/client';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useGridFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/social/user/data';
import SocialUserPage from '../../dushan-frontend/apps/web-ele/src/views/system/social/user/index.vue';
import SocialUserDetail from '../../dushan-frontend/apps/web-ele/src/views/system/social/user/modules/detail.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const { get, gridState } = vi.hoisted(() => ({
  get: vi.fn(),
  gridState: { rows: [] as Record<string, unknown>[] },
}));

vi.mock('#/api/request', () => ({ requestClient: { get } }));
vi.mock('#/adapter/vxe-table', async () => {
  const { defineComponent, h: createVNode } = await import('vue');
  return {
    ACTION_ICON: { VIEW: 'view' },
    TableAction: () => null,
    useVbenVxeGrid: vi.fn(() => {
      const Grid = defineComponent({
        name: 'MockSocialUserGrid',
        setup(_props, { slots }) {
          return () =>
            createVNode(
              'div',
              { class: 'mock-social-user-grid' },
              gridState.rows.map((row) =>
                createVNode(
                  'div',
                  { class: 'mock-row', key: String(row.id) },
                  slots.type ? slots.type({ row }) : [String(row.type)],
                ),
              ),
            );
        },
      });
      return [Grid, {}];
    }),
  };
});
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictData: () => undefined,
    getDictOptions: () => [{ label: '钉钉', value: 20 }],
  }),
}));

const PROVIDERS = [
  {
    codeParameter: 'code',
    mode: 'browser',
    name: '钉钉',
    source: 'DINGTALK',
    type: 20,
  },
  {
    codeParameter: 'code',
    mode: 'browser',
    name: '飞书',
    source: 'FEISHU',
    type: 50,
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
    if (url.startsWith('/system/social/user/get')) {
      return {
        avatar: '',
        createTime: '2026-01-01T00:00:00',
        id: '9',
        nickname: 'octocat',
        openid: 'gh-123',
        type: 53,
        updateTime: '2026-01-01T00:00:00',
      };
    }
    return { items: [], total: 0 };
  });
});

afterAll(() => vi.dynamicImportSettled());

it('社交用户搜索表单使用与社交客户端一致的 /system/social/client/types 接口', () => {
  const schema = useGridFormSchema();
  const typeField = schema.find((item) => item.fieldName === 'type');
  expect(typeField?.component).toBe('ApiSelect');
  expect(typeField?.componentProps).toMatchObject({
    api: getSocialProviderTypes,
    labelField: 'name',
    valueField: 'type',
  });
});

it('社交用户列表将 40-68 号段平台类型按接口返回名称展示', async () => {
  gridState.rows = [
    { id: '1', nickname: 'dev', openid: 'o1', type: 53 },
    { id: '2', nickname: 'pm', openid: 'o2', type: 50 },
  ];

  const app = createApp(SocialUserPage);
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
    expect(host.textContent).toContain('GitHub');
    expect(host.textContent).toContain('飞书');
  });
  expect(host.textContent).not.toContain('53');
  expect(host.textContent).not.toContain('50');
});

it('社交用户详情弹窗将非字典平台类型按接口返回名称展示', async () => {
  const [Modal, modal] = useVbenModal({ connectedComponent: SocialUserDetail });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.setData({ id: '9' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(get).toHaveBeenCalledWith('/system/social/client/types');
    expect(document.body.textContent).toContain('GitHub');
    expect(document.body.textContent).toContain('octocat');
  });
});
