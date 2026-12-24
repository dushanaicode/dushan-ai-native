import type { Component } from 'vue';

import { createApp, h, KeepAlive, nextTick, type VNode } from 'vue';
import { createMemoryHistory, createRouter, RouterView } from 'vue-router';

import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { expect, it, onTestFinished, vi } from 'vitest';

import Todo from '#/views/bpm/todo/index.vue';
import Customers from '#/views/crm/customer/index.vue';
import Messages from '#/views/system/notification/notice-message/index.vue';
import Orders from '#/views/trade/order/index.vue';
import Refunds from '#/views/trade/refund/index.vue';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  fields: {} as Record<string, unknown>,
}));
vi.mock('#/api/request', () => ({ requestClient: { get: api.get } }));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/services/realtime', () => ({ useRealtime: () => undefined }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/views/bpm/modules/approval-detail.vue', () => ({
  default: () => null,
}));
vi.mock('#/views/crm/customer/modules/detail.vue', () => ({
  default: () => null,
}));
vi.mock('#/views/crm/customer/modules/form.vue', () => ({
  default: () => null,
}));
vi.mock('#/views/crm/customer/modules/receivables.vue', () => ({
  default: () => null,
}));
vi.mock('#/views/trade/order/modules/detail.vue', () => ({
  default: () => null,
}));
vi.mock('#/views/trade/refund/modules/detail.vue', () => ({
  default: () => null,
}));
vi.mock(
  '#/views/system/notification/notice-message/modules/detail.vue',
  () => ({ default: () => null }),
);
vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: { VIEW: 'view' },
  TableAction: () => null,
  useVbenVxeGrid: ({
    formOptions,
    gridOptions: { proxyConfig },
  }: {
    formOptions?: { schema: { defaultValue?: unknown; fieldName: string }[] };
    gridOptions: {
      proxyConfig: {
        autoLoad: boolean;
        ajax: {
          query: (
            ctx: { page: { currentPage: number; pageSize: number } },
            values: Record<string, unknown>,
          ) => Promise<unknown>;
        };
      };
    };
  }) => {
    const defaults = Object.fromEntries(
      (formOptions ? formOptions.schema : [])
        .filter((f) => f.defaultValue !== undefined)
        .map((f) => [f.fieldName, f.defaultValue]),
    );
    api.fields = { ...defaults };
    const submitForm = () =>
      proxyConfig.ajax.query(
        { page: { currentPage: 1, pageSize: 10 } },
        { ...api.fields },
      );
    if (proxyConfig.autoLoad !== false) void submitForm();
    return [
      () => null,
      {
        isMountedState: () => true,
        reload: submitForm,
        formApi: {
          resetForm: () => {
            api.fields = { ...defaults };
          },
          setFieldValue: (name: string, value: unknown) => {
            api.fields[name] = value;
          },
          submitForm,
        },
      },
    ];
  },
}));

const pages = [
  {
    component: Orders,
    path: '/trade/order',
    field: 'state',
    value: 'TO_FULFILL',
    other: 'COMPLETED',
    invalid: 'REQUESTED',
  },
  {
    component: Refunds,
    path: '/trade/refund',
    field: 'state',
    value: 'REQUESTED',
    other: 'REJECTED',
    invalid: 'TO_FULFILL',
  },
  {
    component: Messages,
    path: '/my-notice-message',
    field: 'readStatus',
    value: false,
    other: true,
    invalid: '0',
  },
];

async function mount(
  page: { component: Component; path: string },
  url: string,
) {
  api.get.mockReset().mockResolvedValue({ items: [], total: 0 });
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: page.path, component: page.component },
      { path: '/home', component: { render: () => null } },
    ],
  });
  await router.push(url);
  const app = createApp(() =>
    h(RouterView, null, {
      default: ({ Component }: { Component: VNode }) =>
        h(KeepAlive, () => Component),
    }),
  );
  const pinia = createPinia();
  app.use(pinia).use(router);
  useAccessStore(pinia).setAccessCodes([
    'bpm:task:todo',
    'crm:customer:query',
    'crm:receivable:query',
    'trade:order:query',
    'trade:refund:query',
  ]);
  const host = document.createElement('div');
  app.mount(host);
  onTestFinished(() => app.unmount());
  await nextTick();
  return { host, router };
}

it('从首页返回已打开的客户名单，只按全部待跟进查一次', async () => {
  const path = '/crm/customer';
  const url = path + '?due=pending&pageKey=' + path;
  const { host, router } = await mount({ component: Customers, path }, url);
  function checkPending() {
    expect(api.get).toHaveBeenCalledOnce();
    expect(api.get.mock.calls[0]![0]).toBe('/crm/customer/page');
    expect(api.get.mock.calls[0]![1].params).toEqual({
      due: 'pending',
      page: 1,
      pageSize: 10,
    });
  }
  await vi.waitFor(checkPending);
  const overdue = host.querySelector<HTMLInputElement>(
    'input[value="overdue"]',
  )!;
  overdue.checked = true;
  overdue.dispatchEvent(new Event('change'));
  await vi.waitFor(() =>
    expect(api.get.mock.calls.at(-1)![1].params.due).toBe('overdue'),
  );
  const name = () =>
    host.querySelector<HTMLInputElement>('input[placeholder="crm.search"]')!;
  name().value = '渡山';
  name().dispatchEvent(new Event('input'));
  host.querySelector<HTMLElement>('#tab-CUSTOMER')!.click();
  await vi.waitFor(() =>
    expect(api.get.mock.calls.at(-1)![1].params).toMatchObject({
      name: '渡山',
      stage: 'CUSTOMER',
    }),
  );
  api.get.mockClear();
  await router.push('/home');
  await router.push(path);
  await nextTick();
  expect(name().value).toBe('渡山');
  expect(host.querySelector('#tab-CUSTOMER')!.classList).toContain('is-active');
  expect(api.get).not.toHaveBeenCalled();

  await router.push('/home');
  await router.push(url);
  await vi.waitFor(checkPending);
  expect(name().value).toBe('');
  expect(host.querySelector('#tab-pending')!.classList).toContain('is-active');
  expect(
    host.querySelector<HTMLInputElement>('input[value="pending"]')!.checked,
  ).toBe(true);
});

it('首页待我审批清空缓存的单号，只查一次全部待办', async () => {
  const path = '/bpm/todo';
  const url = path + '?todo=all&pageKey=' + path;
  const { router } = await mount({ component: Todo, path }, url);
  await vi.waitFor(() => expect(api.get).toHaveBeenCalledOnce());
  api.fields.entryNo = 'old';
  api.get.mockClear();
  await router.push('/home');
  await router.push(url);
  await vi.waitFor(() => expect(api.get).toHaveBeenCalledOnce());
  expect(api.fields).toEqual({});
  expect(api.get.mock.calls[0]![0]).toBe('/bpm/task/todo-page');
  expect(api.get.mock.calls[0]![1].params).toEqual({ page: 1, pageSize: 10 });
});

it.each(pages)(
  '$path 首次及再次从首页进入时，筛选表单和实际请求都只使用卡片条件',
  async (page) => {
    const { field, value, path, other } = page;
    const url = path + '?' + field + '=' + value;
    const { router } = await mount(page, url);
    function check(count: number, expected: boolean | string) {
      expect(api.fields).toEqual({ [field]: expected });
      expect(api.get).toHaveBeenCalledTimes(count);
      expect(api.get.mock.calls.at(-1)![1].params).toEqual({
        page: 1,
        pageSize: 10,
        [field]: expected,
      });
    }
    await vi.waitFor(() => check(1, value));
    api.fields[field] = other;
    api.fields[field === 'state' ? 'orderNo' : 'noticeTitle'] = 'old';
    await router.push('/home');
    await router.push(url);
    await vi.waitFor(() => check(2, value));
    await router.push(path + '?' + field + '=' + other);
    await vi.waitFor(() => check(3, other));
    await router.push(path + '?' + field + '=' + page.invalid);
    await vi.waitFor(() => expect(api.get).toHaveBeenCalledTimes(4));
    expect(api.fields).toEqual({});
    expect(api.get.mock.calls.at(-1)![1].params).toEqual({
      page: 1,
      pageSize: 10,
    });
  },
);

it.each(pages)('$path 无参、非法枚举或重复参数时使用默认列表', async (page) => {
  const { field, invalid, value, path } = page;
  for (const query of [
    '',
    '?' + field + '=' + invalid,
    '?' + field + '=' + value + '&' + field + '=' + value,
  ]) {
    await mount(page, path + query);
    expect(api.fields).toEqual({});
    expect(api.get).toHaveBeenCalledOnce();
    expect(api.get.mock.calls[0][1].params).toEqual({ page: 1, pageSize: 10 });
  }
});
