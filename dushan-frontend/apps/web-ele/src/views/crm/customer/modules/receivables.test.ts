import type { Slots } from 'vue';

import type { Receivable } from '#/api/crm/receivable';

import { createApp, defineComponent, h } from 'vue';

import { beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';

import Receivables from './receivables.vue';

const api = vi.hoisted(() => ({
  confirm: vi.fn(),
  get: vi.fn(),
  info: vi.fn(),
  mine: vi.fn(),
  put: vi.fn(),
  query: vi.fn(),
  success: vi.fn(),
  warning: vi.fn(),
}));

let generation: string;
let row: Receivable;
let canQuery: boolean;

vi.mock('#/api/request', () => ({ requestClient: api }));
vi.mock('#/api/bpm', () => ({ getMyApprovalPage: api.mine }));
vi.mock('#/locales', () => ({
  $t: (key: string, args: string[] = []) => [key, ...args].join(' '),
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    capture: () => ({ generation, token: 'test' }),
    subscribe: () => vi.fn(),
  }),
}));
vi.mock('@vben/access', () => ({
  useAccess: () => ({
    hasAccessByCodes: ([code]: string[]) =>
      code !== 'bpm:instance:query' || canQuery,
  }),
}));
vi.mock('@vben/common-ui', async (original) => ({
  ...(await original<typeof import('@vben/common-ui')>()),
  confirm: api.confirm,
}));
vi.mock('element-plus', async (original) => ({
  ...(await original<typeof import('element-plus')>()),
  ElMessage: api,
}));
vi.mock('#/views/bpm/modules/approval-detail.vue', () => ({
  default: defineComponent({
    props: {
      instanceId: { type: String, required: true },
      visible: { type: Boolean, required: true },
    },
    emits: ['changed', 'update:visible'],
    setup:
      (props, { emit }) =>
      () =>
        props.visible &&
        h('button', { onClick: () => emit('changed') }, props.instanceId),
  }),
}));
vi.mock('#/adapter/vxe-table', () => ({
  useVbenVxeGrid: () => [
    (_: unknown, { slots }: { slots: Slots }) =>
      h(
        'div',
        ['due', 'approval', 'actions'].map((name) => slots[name]!({ row })),
      ),
    { query: api.query },
  ],
  TableAction: ({
    actions,
  }: {
    actions: { ifShow: boolean; label: string; onClick: () => void }[];
  }) =>
    actions
      .filter((action) => action.ifShow)
      .map((action) => h('button', { onClick: action.onClick }, action.label)),
}));

beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  api.confirm.mockResolvedValue(undefined);
  generation = 'first';
  canQuery = true;
  row = {
    id: '501',
    customerId: '7',
    customerName: '青禾',
    title: '尾款',
    entryNo: 'test',
    amountFen: 100_001,
    state: 'OPEN',
    closedAt: null,
    dueDate: '2026-01-01',
    overdue: true,
    approving: false,
    approvalEnabled: true,
    approvalRuleVersion: 3,
    approvalInstanceId: null,
    canViewApproval: false,
  };
});

function mount() {
  const host = document.createElement('div');
  const app = createApp(Receivables);
  app.mount(host);
  onTestFinished(() => app.unmount());
  return host;
}

function click(host: HTMLElement, text: string) {
  const button = [...host.querySelectorAll('button')].find(
    (el) => el.textContent?.trim() === text,
  );
  expect(button).toBeDefined();
  button!.click();
}

it.each(['settle', 'void'])(
  '停用时 %s 只传原单编号，按布尔回执刷新',
  async (action) => {
    row.approvalEnabled = false;
    canQuery = false;
    api.put.mockResolvedValue(true);
    click(mount(), `crm.${action}`);
    await vi.waitFor(() =>
      expect(api.success).toHaveBeenCalledWith('crm.success'),
    );
    expect(api.put).toHaveBeenCalledWith(
      `/crm/receivable/${action}`,
      { id: '501' },
      expect.anything(),
    );
    expect(api.query).toHaveBeenCalledOnce();
  },
);

it('启用时复核金额、规则版本和新请求号，回执显示实例号', async () => {
  api.put.mockResolvedValue({ result: 'SUBMITTED', instanceId: '701' });
  click(mount(), 'crm.submit');
  await vi.waitFor(() =>
    expect(api.success).toHaveBeenCalledWith('crm.submitted 701'),
  );
  expect(api.confirm).toHaveBeenCalledWith({
    content: 'crm.submitPrompt 青禾 尾款 1000.01',
  });
  expect(api.put).toHaveBeenCalledWith(
    '/crm/receivable/settle',
    {
      id: '501',
      ruleVersion: 3,
      requestId: expect.stringMatching(
        /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/,
      ),
    },
    expect.anything(),
  );
});

it.each([1_004_002_001, 1_004_002_004])(
  '规则或占用变化 %i 刷新列表，不重发',
  async (code) => {
    api.put.mockRejectedValue(
      new BusinessError({ code, data: null, message: 'test', error: null }, {}),
    );
    click(mount(), 'crm.submit');
    await vi.waitFor(() => expect(api.query).toHaveBeenCalledOnce());
    expect(api.put).toHaveBeenCalledOnce();
    expect(api.success).not.toHaveBeenCalled();
  },
);

it('无本人发起查询权不能送审，仍可作废', () => {
  canQuery = false;
  const host = mount();
  expect(host.textContent).not.toContain('crm.submit');
  expect(host.textContent).toContain('crm.void');
});

it('停用后在途仍逾期且不可关单，详情仅按服务端授权打开', async () => {
  row.approvalEnabled = false;
  row.approving = true;
  const host = mount();
  expect(host.textContent).toContain('crm.overdue');
  expect(host.textContent).toContain('crm.approving');
  expect(host.querySelectorAll('button')).toHaveLength(0);
  row.approvalInstanceId = '701';
  const admin = mount();
  expect(admin.textContent).toContain('701');
  expect(admin.querySelectorAll('button')).toHaveLength(0);
  row.canViewApproval = true;
  const viewer = mount();
  click(viewer, 'crm.viewApproval');
  await vi.waitFor(() =>
    expect(viewer.querySelectorAll('button')).toHaveLength(2),
  );
  click(viewer, '701');
  expect(api.query).toHaveBeenCalledOnce();
});

it.each([1_012_002, 1_012_017])('提交异常 %i 按原键核对', async (code) => {
  api.put.mockRejectedValue(
    new BusinessError({ code, data: null, message: 'test', error: null }, {}),
  );
  api.mine.mockResolvedValue({ items: [], total: 0 });
  const host = mount();
  click(host, 'crm.submit');
  await vi.waitFor(() => expect(api.warning).toHaveBeenCalledOnce());
  const { requestId } = api.put.mock.calls[0]![1];
  expect(api.mine).toHaveBeenNthCalledWith(
    1,
    { page: 1, pageSize: 1, requestId },
    expect.anything(),
  );
  expect(api.get).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain('crm.submit');
  const reopened = mount();
  expect(reopened.textContent).not.toContain('crm.submit');
  api.mine.mockResolvedValue({
    items: [
      {
        requestId,
        instanceId: '701',
        receivableId: '501',
        status: 'REJECTED',
      },
    ],
    total: 1,
  });
  click(reopened, 'crm.checkApproval');
  await vi.waitFor(() =>
    expect(api.info).toHaveBeenCalledWith(
      'crm.approvalVerified 701 crm.REJECTED',
    ),
  );
  expect(api.put).toHaveBeenCalledOnce();
  expect(api.mine).toHaveBeenCalledTimes(2);
  expect(api.mine).toHaveBeenLastCalledWith(
    { page: 1, pageSize: 1, requestId },
    expect.anything(),
  );
  expect(reopened.textContent).toContain('crm.submit');
});

it('非法回执和错单不能解锁，不向下一次登录传递核对状态', async () => {
  api.put.mockResolvedValue({ result: 'SUBMITTED', instanceId: 701 });
  api.mine.mockImplementation(({ requestId }) => ({
    total: 1,
    items: [
      { requestId, instanceId: '701', receivableId: '502', status: 'RUNNING' },
    ],
  }));
  const host = mount();
  click(host, 'crm.submit');
  await vi.waitFor(() => expect(api.warning).toHaveBeenCalledOnce());
  expect(api.mine).toHaveBeenCalledOnce();
  expect(host.textContent).toContain('crm.checkApproval');
  expect(api.success).not.toHaveBeenCalled();
  generation = 'second';
  expect(mount().textContent).toContain('crm.submit');
  expect(api.put).toHaveBeenCalledOnce();
});

it('直办断线后按单号核对，仍待收不能视为未执行', async () => {
  row.approvalEnabled = false;
  api.put.mockRejectedValue(new TypeError('offline'));
  api.get.mockResolvedValue({ items: [row], total: 1 });
  const host = mount();
  click(host, 'crm.settle');
  await vi.waitFor(() => expect(api.warning).toHaveBeenCalledOnce());
  expect(host.textContent).toContain('crm.check');
  expect(api.get).toHaveBeenCalledWith(
    '/crm/receivable/page',
    expect.objectContaining({
      params: { entryNo: 'test', page: 1, pageSize: 1 },
    }),
  );
  expect(api.success).not.toHaveBeenCalled();
});
