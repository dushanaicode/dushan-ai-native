import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { getCustomerPage } from '#/api/crm/customer';
import { formatFen, getReceivablePage, parseFen } from '#/api/crm/receivable';
import { setupI18n } from '#/locales';
import { menusToRoutes } from '#/router/menu-adapter';
import { customerFilter, useCrmAccess } from '#/views/crm/customer/data';
import Detail from '#/views/crm/customer/modules/detail.vue';
import Form from '#/views/crm/customer/modules/form.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const requestClient = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient }));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

beforeEach(() => {
  vi.resetAllMocks();
});

async function mount(
  component: typeof Detail | typeof Form,
  permissions: string[],
) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes(permissions);
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({ render: () => h(Modal) });
  app.use(pinia);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return modal;
}

describe('客户跟进工作台', () => {
  it('档案与跟进读取中可按 Esc 关闭并中止两个请求', async () => {
    const modal = await mount(Detail, ['crm:customer:query']);
    requestClient.get.mockReturnValue(new Promise(() => {}));
    modal.setData({ id: '1', convertNow: false }).open();
    await vi.waitFor(() => {
      expect(requestClient.get).toHaveBeenCalledTimes(2);
      expect(document.querySelector('[role=dialog]')).toBeTruthy();
    });
    document.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
    );
    await vi.waitFor(() => expect(modal.state.isOpen).toBe(false));
    for (const [, config] of requestClient.get.mock.calls) {
      expect(config.signal.aborted).toBe(true);
    }
  });
  it('切换列表不沿用旧阶段，核对单号不限定状态', async () => {
    requestClient.get.mockResolvedValue({ items: [], total: 0 });
    const config = { signal: new AbortController().signal };
    await getCustomerPage(
      {
        ...customerFilter('pending', 'today', ' 青禾 '),
        page: 2,
        pageSize: 10,
      },
      config,
    );
    expect(requestClient.get).toHaveBeenCalledWith('/crm/customer/page', {
      ...config,
      params: { name: '青禾', page: 2, pageSize: 10, due: 'today' },
    });
    expect(customerFilter('LEAD', 'future', '')).toEqual({ stage: 'LEAD' });
    expect(customerFilter('CUSTOMER', 'overdue', '')).toEqual({
      stage: 'CUSTOMER',
    });
    await getReceivablePage({ entryNo: 'check' }, config);
    expect(requestClient.get).toHaveBeenCalledWith('/crm/receivable/page', {
      ...config,
      params: { entryNo: 'check' },
    });
  });
  it.each([
    ['0.01', 1],
    ['128.50', 12_850],
    ['99999999.99', 9_999_999_999],
    ['0.29', 29],
    ['1.20', 120],
  ] as const)('金额精确往返 %s', (text, fen) => {
    expect(parseFen(text)).toBe(fen);
    expect(formatFen(fen)).toBe(text);
  });
  it.each(['0', '0.00', '-1', '1.001', '1e3', '', 'NaN', '100000000', '1.'])(
    '拒绝 %s',
    (text) => expect(parseFen(text)).toBeNull(),
  );
  it('应收动作要求同时拥有两项查询和动作权限', () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const store = useAccessStore(pinia);
    const permissions = [
      'crm:customer:query',
      'crm:receivable:query',
      'crm:receivable:settle',
    ];
    const can = useCrmAccess();
    for (const code of permissions) {
      store.setAccessCodes(permissions.filter((value) => value !== code));
      expect(can('receivable:settle')).toBe(false);
    }
    store.setAccessCodes(permissions);
    expect(can('receivable:settle')).toBe(true);
    expect(can('receivable:void')).toBe(false);
  });
  it('只查档案不显示写入口，不预取金额，换档后丢弃旧响应', async () => {
    const modal = await mount(Detail, ['crm:customer:query']);
    const old = createDeferred<unknown>();
    const record = {
      id: '2',
      name: '新档案',
      contacts: [],
      stage: 'CUSTOMER',
      source: null,
      nextFollowDate: null,
      convertedAt: null,
    };
    requestClient.get.mockImplementation(async (path, { params }) => {
      if (path === '/crm/follow-up/page') return { items: [], total: 0 };
      return params.id === '1' ? old.promise : record;
    });
    modal.setData({ id: '1', convertNow: false }).open();
    await vi.waitFor(() => expect(requestClient.get).toHaveBeenCalledTimes(2));
    await modal.close();
    await nextTick();
    modal.setData({ id: '2', convertNow: false }).open();
    await vi.waitFor(
      () => expect(document.body.textContent).toContain('新档案'),
      { timeout: 3000 },
    );
    expect(document.body.textContent).not.toContain('#2');
    old.resolve({ ...record, id: '1', name: '旧档案' });
    await vi.dynamicImportSettled();
    expect(document.body.textContent).not.toContain('旧档案');
    expect(
      [...document.querySelectorAll('button')]
        .map((button) => button.textContent)
        .join(','),
    ).not.toMatch(/登记应收|新增联系人|记录跟进/);
    expect(requestClient.get.mock.calls.map(([path]) => path)).toEqual([
      '/crm/customer/get',
      '/crm/follow-up/page',
      '/crm/customer/get',
      '/crm/follow-up/page',
    ]);
  });
  it('只翻译默认 CRM 菜单，保留改名和同名的其他菜单', () => {
    const titles = (group: string, page: string) => {
      const routes = menusToRoutes(
        [
          {
            id: '10000000300001',
            kind: 'group',
            path: '/crm',
            title: group,
            order: 1,
            children: [
              {
                id: '10000000300101',
                kind: 'page',
                path: 'customer',
                title: page,
                order: 1,
                children: [],
              },
              {
                id: '42',
                kind: 'page',
                path: 'another',
                title: '客户跟进',
                order: 2,
                children: [],
              },
            ],
          },
        ],
        {
          '../views/_core/fallback/coming-soon.vue': async () => ({
            default: Form,
          }),
        },
        { RouterView: async () => Detail },
        new Set(),
      );
      return [
        routes[0]!.meta!.title,
        ...routes[0]!.children!.map((child) => child.meta!.title),
      ];
    };
    expect(titles('客户管理', '客户跟进')).toEqual([
      'crm.group',
      'crm.title',
      '客户跟进',
    ]);
    expect(titles('业务', '我的台账')).toEqual([
      '业务',
      '我的台账',
      '客户跟进',
    ]);
  });

  async function newLeadForm() {
    const modal = await mount(Form, [
      'crm:customer:query',
      'crm:customer:create',
    ]);
    modal.setData({ kind: 'newLead' }).open();
    const input = await vi.waitFor(
      () => {
        const el = document.querySelector<HTMLInputElement>(
          'input[placeholder="个人或公司名称"]',
        );
        if (!el) throw new Error('等待姓名输入框');
        return el;
      },
      { timeout: 3500 },
    );
    input.value = '青禾';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
    return { modal, input };
  }

  it('创建回执丢失后保留输入并禁止同一表单再次提交', async () => {
    const { modal, input } = await newLeadForm();
    requestClient.post.mockRejectedValueOnce(new Error('connection reset'));
    modal.onConfirm();
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('请先刷新线索列表'),
    );
    expect(input.value).toBe('青禾');
    expect(modal.store.state.confirmDisabled).toBe(true);
    expect(modal.store.state.submitting).toBe(false);
    modal.onConfirm();
    await vi.dynamicImportSettled();
    expect(requestClient.post).toHaveBeenCalledTimes(1);
  });

  it('双击保存只创建一次', async () => {
    const { modal } = await newLeadForm();
    const task = createDeferred<string>();
    requestClient.post.mockReturnValue(task.promise);
    modal.onConfirm();
    modal.onConfirm();
    await vi.waitFor(() => expect(requestClient.post).toHaveBeenCalledTimes(1));
    task.resolve('9');
    await vi.dynamicImportSettled();
    expect(requestClient.post).toHaveBeenCalledTimes(1);
  });
});
