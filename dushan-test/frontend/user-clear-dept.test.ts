import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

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
vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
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
  post.mockResolvedValue('100');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountUserForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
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
  return { modal };
}

function captureFormApis() {
  const capturedForms: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const setValuesSpy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!capturedForms.includes(this)) capturedForms.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => setValuesSpy.mockRestore());
  return capturedForms;
}

it('编辑用户清空归属部门时显式提交 deptId 为 null', async () => {
  const detail = {
    deptId: '100',
    id: '42',
    nickname: '测试用户',
    postIds: [],
    username: 'tester01',
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/user/get')) return detail;
    if (url.includes('/system/dept/simple-list')) {
      return [
        { id: '100', name: '研发部', parentId: '0' },
        { id: '200', name: '测试部', parentId: '0' },
      ];
    }
    return [];
  });

  const capturedForms = captureFormApis();
  const { modal } = await mountUserForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(async () => {
    expect(capturedForms.length).toBeGreaterThan(0);
    const values = await capturedForms[0]!.getValues();
    expect(values.deptId).toBe('100');
  });

  await capturedForms[0]!.setFieldValue('deptId', undefined);
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/user/update',
      expect.objectContaining({
        deptId: null,
        id: '42',
      }),
      { __session: signedInSession },
    ),
  );
});

it('编辑用户更换归属部门时提交新 deptId，原本无部门时省略 deptId', async () => {
  const detail = {
    deptId: '100',
    id: '43',
    nickname: '换部门用户',
    postIds: [],
    username: 'tester02',
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/user/get')) return detail;
    if (url.includes('/system/dept/simple-list')) {
      return [
        { id: '100', name: '研发部', parentId: '0' },
        { id: '200', name: '测试部', parentId: '0' },
      ];
    }
    return [];
  });

  const capturedForms = captureFormApis();
  const { modal } = await mountUserForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(async () => {
    expect(capturedForms.length).toBeGreaterThan(0);
    const values = await capturedForms[0]!.getValues();
    expect(values.deptId).toBe('100');
  });

  await capturedForms[0]!.setFieldValue('deptId', '200');
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/user/update',
      expect.objectContaining({
        deptId: '200',
        id: '43',
      }),
      { __session: signedInSession },
    ),
  );

  put.mockClear();
  const emptyDeptDetail = {
    id: '44',
    nickname: '无部门用户',
    postIds: [],
    username: 'tester03',
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/user/get')) return emptyDeptDetail;
    return [];
  });

  modal.close();
  await nextTick();
  modal.setData({ id: emptyDeptDetail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(async () => {
    const values = await capturedForms[0]!.getValues();
    expect(values.id).toBe('44');
  });

  await capturedForms[0]!.setFieldValue('deptId', undefined);
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const payload = put.mock.calls[0]?.[1] as Record<string, unknown>;
  expect(payload.id).toBe('44');
  expect(payload.deptId).toBeUndefined();
});
