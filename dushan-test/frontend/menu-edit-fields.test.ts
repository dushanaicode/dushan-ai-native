import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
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

it('编辑不缓存且 componentName 与 permission 为 null 的页面菜单能通过校验并保留 alwaysShow 与 dataPermission', async () => {
  const detail = {
    alwaysShow: false,
    component: 'system/menu/index',
    componentName: null,
    dataPermission: true,
    icon: 'ep:menu',
    id: '42',
    keepAlive: false,
    kind: 'page',
    name: '旧页面名',
    parentId: '0',
    path: '/demo-page',
    permission: null,
    sort: 5,
    status: 1,
    url: null,
    visible: true,
  };
  get.mockImplementation(async (url: string) =>
    url.startsWith('/system/permission/menu/get') ? detail : [],
  );
  const validate = vi.spyOn(FormApi.prototype, 'validate');
  onTestFinished(() => validate.mockRestore());

  const { modal } = await mountMenuForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  const nameInput = () =>
    document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入菜单名称"]',
    );
  await vi.waitFor(() => expect(nameInput()?.value).toBe(detail.name));

  const input = nameInput()!;
  input.value = '新页面名';
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() => expect(validate).toHaveBeenCalledTimes(1));
  await expect(validate.mock.results[0]!.value).resolves.toMatchObject({
    valid: true,
  });
  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/menu/update',
      expect.objectContaining({
        alwaysShow: false,
        dataPermission: true,
        id: '42',
        keepAlive: false,
        name: '新页面名',
      }),
      { __session: signedInSession },
    ),
  );
});

it('编辑目录菜单保存时不覆写原有的 alwaysShow 与 dataPermission', async () => {
  const detail = {
    alwaysShow: false,
    component: null,
    componentName: null,
    dataPermission: true,
    icon: 'ep:folder',
    id: '43',
    keepAlive: true,
    kind: 'group',
    name: '旧目录',
    parentId: '0',
    path: '/demo-group',
    permission: null,
    sort: 1,
    status: 1,
    url: null,
    visible: true,
  };
  get.mockImplementation(async (url: string) =>
    url.startsWith('/system/permission/menu/get') ? detail : [],
  );

  const { modal } = await mountMenuForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  const nameInput = () =>
    document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入菜单名称"]',
    );
  await vi.waitFor(() => expect(nameInput()?.value).toBe(detail.name));

  const input = nameInput()!;
  input.value = '新目录';
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/menu/update',
      expect.objectContaining({
        alwaysShow: false,
        dataPermission: true,
        id: '43',
        name: '新目录',
      }),
      { __session: signedInSession },
    ),
  );
});
