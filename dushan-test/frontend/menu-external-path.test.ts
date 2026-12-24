import type { MenuNode } from '../../dushan-frontend/apps/web-ele/src/router/menu-adapter';

import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { menusToRoutes } from '../../dushan-frontend/apps/web-ele/src/router/menu-adapter';
import MenuForm from '../../dushan-frontend/apps/web-ele/src/views/system/menu/modules/form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '开启', value: 1 },
      { label: '关闭', value: 0 },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{}', { status: 200 })),
  );
  get.mockResolvedValue([]);
  post.mockResolvedValue('100');
  put.mockResolvedValue(true);
});

afterAll(() => {
  vi.unstubAllGlobals();
  return vi.dynamicImportSettled();
});

async function mountMenuForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: MenuForm });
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

function setInputValue(placeholder: string, value: string) {
  const input = document.querySelector<HTMLInputElement>(
    `input[placeholder="${placeholder}"]`,
  );
  expect(input).not.toBeNull();
  input!.value = value;
  input!.dispatchEvent(new Event('input', { bubbles: true }));
}

it.each(['link', 'iframe'] as const)(
  '新建 %s 菜单时显示路由地址，空路由地址和非法 URL 校验失败，合法值提交成功',
  async (kind) => {
    const validate = vi.spyOn(FormApi.prototype, 'validate');
    onTestFinished(() => validate.mockRestore());
    const { modal } = await mountMenuForm();

    modal.setData({ kind, parentId: '0' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(
        document.querySelector('input[placeholder="请输入路由地址"]'),
      ).not.toBeNull();
      expect(
        document.querySelector(
          'input[placeholder="请输入外部地址（http/https）"]',
        ),
      ).not.toBeNull();
    });

    setInputValue('请输入菜单名称', `测试-${kind}`);
    setInputValue('请输入外部地址（http/https）', 'https://example.com/docs');
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(validate).toHaveBeenCalledTimes(1));
    await expect(validate.mock.results[0]!.value).resolves.toMatchObject({
      valid: false,
    });
    expect(post).not.toHaveBeenCalled();

    setInputValue('请输入路由地址', `/ext-${kind}`);
    setInputValue(
      '请输入外部地址（http/https）',
      'https://user:pass@example.com/docs',
    );
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(validate).toHaveBeenCalledTimes(2));
    await expect(validate.mock.results[1]!.value).resolves.toMatchObject({
      valid: false,
    });
    expect(post).not.toHaveBeenCalled();

    setInputValue('请输入外部地址（http/https）', 'https://example.com/docs');
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(validate).toHaveBeenCalledTimes(3));
    await expect(validate.mock.results[2]!.value).resolves.toMatchObject({
      valid: true,
    });
    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith(
        '/system/permission/menu/create',
        expect.objectContaining({
          kind,
          name: `测试-${kind}`,
          parentId: '0',
          path: `/ext-${kind}`,
          url: 'https://example.com/docs',
        }),
        { __session: signedInSession },
      ),
    );
  },
);

it('menusToRoutes 正常注册顶级与子级外链及内嵌菜单', () => {
  const Page = { render: () => null };
  const pageMap = {
    '../views/_core/fallback/coming-soon.vue': async () => ({ default: Page }),
  };
  const layouts = {
    ExternalLinkView: async () => Page,
    IFrameView: async () => Page,
    RouterView: async () => Page,
  };
  const menus: MenuNode[] = [
    {
      children: [],
      id: '101',
      kind: 'link',
      order: 1,
      path: '/docs',
      title: '外链文档',
      url: 'https://example.com/docs',
    },
    {
      children: [
        {
          children: [],
          id: '103',
          kind: 'iframe',
          order: 1,
          path: 'embed',
          title: '内嵌子页',
          url: 'https://example.com/embed',
        },
      ],
      id: '102',
      kind: 'group',
      order: 2,
      path: '/tools',
      title: '工具目录',
    },
  ];

  const routes = menusToRoutes(menus, pageMap, layouts, new Set(['/']));
  expect(routes).toHaveLength(2);
  expect(routes[0]).toMatchObject({
    component: 'ExternalLinkView',
    meta: expect.objectContaining({ link: 'https://example.com/docs' }),
    path: '/docs',
  });
  expect(routes[1]?.children?.[0]).toMatchObject({
    component: 'IFrameView',
    meta: expect.objectContaining({ iframeSrc: 'https://example.com/embed' }),
    path: '/tools/embed',
  });
});
