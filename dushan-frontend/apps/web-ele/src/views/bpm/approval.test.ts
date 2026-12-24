import type { ApprovalRule } from '#/api/bpm';

import { createApp, h, ref } from 'vue';
import { routeLocationKey, START_LOCATION } from 'vue-router';

import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import {
  getApprovalRule,
  getMyApprovalPage,
  saveApprovalRule,
} from '#/api/bpm';
import { BusinessError } from '#/api/business-error';
import en from '#/locales/langs/en-US/bpm.json';
import zh from '#/locales/langs/zh-CN/bpm.json';

import ApprovalList from './components/approval-list.vue';
import ApprovalDetail from './modules/approval-detail.vue';
import { needsVerification, validReason } from './operation';
import { buildRule, formValues, matchesSave } from './rule/data';
import RulePage from './rule/index.vue';
import Terminate from './rule/terminate.vue';

const client = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
const confirm = vi.hoisted(() => vi.fn());
const snapshot = vi.hoisted(() => ({
  generation: 'a',
  token: 'active',
  userId: '11',
}));
const permissions = new Set<string>();
const grid = vi.hoisted(() => vi.fn());
vi.mock('#/adapter/vxe-table', () => ({
  TableAction: {},
  useVbenVxeGrid: (options: unknown) => {
    grid(options);
    return [() => h('div'), {}];
  },
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () =>
      ['PENDING', 'APPROVED', 'REJECTED', 'CANCELLED'].map((value) => ({
        value,
      })),
  }),
}));
vi.mock('element-plus/es/components/switch/style/css', () => ({}));
vi.mock('element-plus/es/components/input/style/css', () => ({}));
vi.mock('#/api/request', () => ({ requestClient: client }));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    capture: () => ({ ...snapshot }),
    subscribe: () => () => {},
  }),
}));
vi.mock('#/locales', () => ({
  $t: (key: string, args: string[] = []) => [key, ...args].join(' '),
  $te: () => false,
}));
vi.mock('#/components', async () => ({
  ...(await import('#/components/description/use-description')),
  DictTag: {
    props: ['value'],
    render(this: { value: string }) {
      return h('span', this.value);
    },
  },
}));
vi.mock('@vben/access', () => ({
  useAccess: () => ({
    hasAccessByCodes: (codes: string[]) =>
      codes.some((code) => permissions.has(code)),
    hasAccessByRoles: () => permissions.has('super_admin'),
  }),
}));
vi.mock('@vben/common-ui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@vben/common-ui')>()),
  confirm,
}));
vi.mock('#/services/user-select/ports', () => ({
  createUserSelectPorts: () => ({
    selected: async (ids: string[]) =>
      ids.map((id) => ({ id, label: 'employee-' + id })),
  }),
}));

const connectionFailed = new BusinessError(
  { code: 1_012_002, message: '', data: null, error: null },
  {},
);

const initial: ApprovalRule = {
  bizType: 'CRM_RECEIVABLE_SETTLE',
  version: 1,
  enabled: false,
  firstUserIds: [],
  secondUserIds: [],
  ccUserIds: [],
  thresholdFen: null,
};
const rule = {
  ...initial,
  enabled: true,
  firstUserIds: ['11', '12'],
  secondUserIds: ['13'],
  ccUserIds: ['15'],
  thresholdFen: 1_000_000,
};
const time = '2026-12-21T00:01:00Z';
const summary = {
  instanceId: '701',
  bizType: rule.bizType,
  receivableId: '501',
  entryNo: 'R-1',
  customerId: '3',
  customerName: 'Acme',
  title: 'Invoice',
  amountFen: 1_000_001,
  dueDate: '2026-12-20',
  starterId: '10',
  starterName: null,
  startedAt: time,
  status: 'RUNNING',
  currentStep: 1,
  finishedAt: null,
};
const person = {
  userId: '11',
  displayName: null,
  assignedAt: time,
  finishedAt: null,
  opinion: null,
  taskStatus: 'PENDING',
};
const detail = {
  ...summary,
  ruleVersion: 1,
  thresholdFen: rule.thresholdFen,
  needsSecond: true,
  steps: [
    { stepNo: 1, assignees: [person] },
    {
      stepNo: 2,
      assignees: [
        { ...person, userId: '13', assignedAt: null, taskStatus: null },
      ],
    },
  ],
  copiedAt: null,
  endBy: null,
  endReason: null,
  myTaskId: '90',
  canApprove: true,
  canReject: true,
  canWithdraw: false,
};

beforeEach(() => {
  vi.resetAllMocks();
  confirm.mockResolvedValue(undefined);
  snapshot.generation = crypto.randomUUID();
  permissions.clear();
  permissions.add('crm:customer:query');
  permissions.add('crm:receivable:query');
});

describe('approval rule', () => {
  it('distinguishes full replacement from omitted groups and partial second steps', async () => {
    expect(buildRule(initial, formValues(initial))).toEqual(initial);
    const one = { ...formValues(rule), threshold: '', secondUserIds: [] };
    expect(buildRule(rule, one)).toMatchObject({
      thresholdFen: null,
      secondUserIds: [],
    });
    expect(buildRule(rule, { ...one, threshold: '0.01' })).toBe('pairRequired');
    expect(buildRule(rule, { ...one, secondUserIds: ['13'] })).toBe(
      'pairRequired',
    );
    expect(buildRule(rule, { ...one, firstUserIds: [] })).toBe('firstRequired');
    client.get.mockResolvedValue({ ...initial, ccUserIds: undefined });
    await expect(getApprovalRule({})).rejects.toThrow();
    await expect(
      saveApprovalRule({ ...rule, firstUserIds: [] }, {}),
    ).rejects.toThrow();
    expect(client.put).not.toHaveBeenCalled();
  });

  it('preserves cents and rejects invalid, duplicate or overlapping groups', () => {
    for (const threshold of ['0', '-1', '1.234', '100000000', '1e3']) {
      expect(buildRule(rule, { ...formValues(rule), threshold })).toBe(
        'invalidAmount',
      );
    }
    expect(
      buildRule(rule, { ...formValues(rule), threshold: '99999999.99' }),
    ).toMatchObject({ thresholdFen: 9_999_999_999 });
    for (const ccUserIds of [['11'], ['13'], ['15', '15']]) {
      expect(buildRule(rule, { ...formValues(rule), ccUserIds })).toBe(
        'overlap',
      );
    }
    for (const firstUserIds of [
      ['00'],
      ['9223372036854775808'],
      Array.from({ length: 101 }, (_, i) => String(i + 1)),
    ]) {
      expect(buildRule(rule, { ...formValues(rule), firstUserIds })).toBe(
        'invalidRule',
      );
    }
  });

  it('checks both version and all groups after a lost response', () => {
    expect(
      matchesSave(rule, { ...rule, version: 2, firstUserIds: ['12', '11'] }),
    ).toBe(true);
    expect(matchesSave(rule, { ...rule, version: 3 })).toBe(false);
    expect(matchesSave(rule, { ...rule, version: 2, ccUserIds: [] })).toBe(
      false,
    );
    expect(
      needsVerification(
        new BusinessError(
          { code: 1_012_017, message: '', data: null, error: null },
          {},
        ),
      ),
    ).toBe(true);
    expect(validReason('文'.repeat(501))).toBe(false);
    expect(validReason('🗂'.repeat(500))).toBe(true);
  });

  it('queries the original request key with its session and rejects unsafe ID types', async () => {
    const params = {
      page: 1,
      pageSize: 1,
      requestId: '1177e498-13df-43e8-8153-21d7254cc15b',
    };
    const mine = { ...summary, requestId: params.requestId, canWithdraw: true };
    const config = { __session: snapshot };
    client.get.mockResolvedValueOnce({ items: [mine], total: 1 });
    expect(await getMyApprovalPage(params, config)).toEqual({
      items: [mine],
      total: 1,
    });
    expect(client.get).toHaveBeenCalledWith('/bpm/instance/my-page', {
      ...config,
      params,
    });
    client.get.mockResolvedValueOnce({
      items: [{ ...mine, instanceId: 701 }],
      total: 1,
    });
    await expect(getMyApprovalPage(params, config)).rejects.toThrow();
  });

  it('has matching translation keys including confirmation and receipt messages', () => {
    expect(Object.keys(en)).toEqual(Object.keys(zh));
    expect(Object.keys(en.confirm)).toEqual(Object.keys(zh.confirm));
    expect(Object.keys(en.result)).toEqual(Object.keys(zh.result));
  });
});

function button(key: string) {
  return [...document.querySelectorAll('button')].find(
    (el) => el.textContent.trim() === 'bpm.' + key,
  );
}
function input(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  el.value = value;
  el.dispatchEvent(new Event('input', { bubbles: true }));
}
function mountModal(data: object) {
  permissions.add('bpm:task:todo');
  permissions.add('bpm:task:handle');
  client.get.mockResolvedValue(data);
  const visible = ref(true);
  const changed = vi.fn();
  const app = createApp({
    render: () =>
      h(ApprovalDetail, {
        instanceId: '701',
        visible: visible.value,
        onChanged: changed,
      }),
  });
  app.directive('loading', {});
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { visible, changed };
}

describe('approval modal', () => {
  it('shows employee IDs only for hidden names and keeps the instance number', async () => {
    const starterId = '790864214566408192';
    const userId = '790864214566408193';
    mountModal({
      ...detail,
      starterId,
      starterName: '渡山',
      steps: [
        {
          stepNo: 1,
          assignees: [{ ...person, userId, displayName: '渡山助理' }],
        },
        detail.steps[1],
      ],
    });
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('渡山助理'),
    );
    const text = document.body.textContent;
    expect(text).toMatch(/渡山(?!助理)/);
    expect(text).not.toContain(starterId);
    expect(text).not.toContain(userId);
    expect(text).toContain('bpm.hidden 13');
    expect(text).toContain('#701');
  });

  it('shows future steps and allows only a single confirmed vote, using the receipt for progress', async () => {
    const { changed } = mountModal(detail);
    await vi.waitFor(() => expect(button('approve')).toBeDefined());
    expect(document.body.textContent).toContain('bpm.upcoming');
    expect(document.body.textContent).toContain('bpm.hidden');
    expect(document.body.textContent).toContain('2026-12-20');
    const textarea = document.querySelector('textarea')!;
    input(textarea, '   ');
    button('reject')!.click();
    expect(confirm).not.toHaveBeenCalled();
    client.put.mockResolvedValue({
      instanceId: '701',
      status: 'RUNNING',
      currentStep: 2,
    });
    client.get.mockResolvedValue({
      ...detail,
      currentStep: 2,
      myTaskId: null,
      canApprove: false,
      canReject: false,
    });
    button('approve')!.click();
    button('approve')!.click();
    await vi.waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(client.put).toHaveBeenCalledTimes(1);
    expect(client.put).toHaveBeenCalledWith(
      '/bpm/task/approve',
      { taskId: '90', opinion: null },
      expect.objectContaining({ allowAuthReplay: false }),
    );
    expect(button('approve')).toBeUndefined();
    expect(document.body.textContent).toContain('bpm.result.RUNNING');
  });

  it('renders copies read-only, including escaped historic comments', async () => {
    mountModal({
      ...detail,
      status: 'APPROVED',
      finishedAt: time,
      endBy: '11',
      currentStep: null,
      copiedAt: time,
      myTaskId: null,
      canApprove: false,
      canReject: false,
      steps: [
        {
          stepNo: 1,
          assignees: [
            {
              ...person,
              finishedAt: time,
              taskStatus: 'APPROVED',
              opinion: '<b>review</b>',
            },
            {
              ...person,
              userId: '12',
              finishedAt: time,
              taskStatus: 'CANCELLED',
            },
          ],
        },
      ],
    });
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('<b>review</b>'),
    );
    expect(document.body.textContent).toContain('CANCELLED');
    expect(document.querySelector('textarea')).toBeNull();
    for (const action of ['approve', 'reject', 'withdraw'])
      expect(button(action)).toBeUndefined();
  });

  it('locks an unconfirmed write and reloads without resending it', async () => {
    mountModal(detail);
    await vi.waitFor(() => expect(button('reject')).toBeDefined());
    input(document.querySelector('textarea')!, '  revise  ');
    client.put.mockRejectedValue(new Error('offline'));
    button('reject')!.click();
    await vi.waitFor(() => expect(button('reload')).toBeDefined());
    expect(client.put).toHaveBeenCalledWith(
      '/bpm/task/reject',
      { taskId: '90', opinion: 'revise' },
      expect.anything(),
    );
    expect(button('approve')).toBeUndefined();
    button('reload')!.click();
    await vi.waitFor(() => expect(client.get).toHaveBeenCalledTimes(3));
    expect(client.put).toHaveBeenCalledTimes(1);
    mountModal(detail);
    await vi.waitFor(() =>
      expect(document.querySelectorAll('[role="dialog"]').length).toBe(2),
    );
    expect(button('approve')).toBeUndefined();
    expect(button('reject')).toBeUndefined();
  });

  it.each([
    ['approve', 'RUNNING', 2],
    ['reject', 'REJECTED', null],
    ['withdraw', 'WITHDRAWN', null],
  ] as const)(
    'locks %s on 1012002 until the original instance advances',
    async (action, status, currentStep) => {
      permissions.add('bpm:instance:query');
      permissions.add('bpm:instance:withdraw');
      const item =
        action === 'withdraw'
          ? {
              ...detail,
              myTaskId: null,
              canApprove: false,
              canReject: false,
              canWithdraw: true,
            }
          : detail;
      const { changed } = mountModal(item);
      await vi.waitFor(() => expect(button(action)).toBeDefined());
      if (action === 'reject')
        input(document.querySelector('textarea')!, 'revise');
      client.put.mockRejectedValueOnce(connectionFailed);
      button(action)!.click();
      await vi.waitFor(() => expect(button('reload')).toBeDefined());
      expect(button(action)).toBeUndefined();
      expect(client.get).toHaveBeenCalledTimes(2);
      client.get.mockResolvedValue({
        ...item,
        status,
        currentStep,
        myTaskId: null,
        canApprove: false,
        canReject: false,
        canWithdraw: false,
      });
      button('reload')!.click();
      await vi.waitFor(() => expect(changed).toHaveBeenCalledTimes(2));
      expect(client.get).toHaveBeenLastCalledWith(
        '/bpm/instance/get',
        expect.objectContaining({ params: { instanceId: '701' } }),
      );
      expect(button('reload')).toBeUndefined();
      expect(client.put).toHaveBeenCalledTimes(1);
    },
  );

  it('withdraws the original instance only and reloads the terminal state', async () => {
    permissions.add('bpm:instance:query');
    permissions.add('bpm:instance:withdraw');
    const mine = {
      ...detail,
      myTaskId: null,
      canApprove: false,
      canReject: false,
      canWithdraw: true,
    };
    const { changed } = mountModal(mine);
    await vi.waitFor(() => expect(button('withdraw')).toBeDefined());
    const withdrawn = {
      instanceId: '701',
      currentStep: null,
      status: 'WITHDRAWN',
    };
    client.put.mockResolvedValue(withdrawn);
    client.get.mockResolvedValue({
      ...mine,
      ...withdrawn,
      canWithdraw: false,
      endBy: '10',
      finishedAt: time,
    });
    button('withdraw')!.click();
    await vi.waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(client.put).toHaveBeenCalledWith(
      '/bpm/instance/withdraw',
      { instanceId: '701' },
      expect.anything(),
    );
    expect(button('withdraw')).toBeUndefined();
  });

  it('cancels a stale detail read on close', async () => {
    const { visible } = mountModal(detail);
    await vi.waitFor(() => expect(client.get).toHaveBeenCalled());
    const signal = client.get.mock.calls[0]![1].signal;
    visible.value = false;
    await vi.waitFor(() => expect(signal.aborted).toBe(true));
  });

  it('stops withdrawal when the session changes during confirmation', async () => {
    permissions.add('bpm:instance:query');
    permissions.add('bpm:instance:withdraw');
    mountModal({
      ...detail,
      myTaskId: null,
      canApprove: false,
      canReject: false,
      canWithdraw: true,
    });
    await vi.waitFor(() => expect(button('withdraw')).toBeDefined());
    confirm.mockImplementationOnce(async () => {
      snapshot.generation = 'b';
    });
    button('withdraw')!.click();
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(client.put).not.toHaveBeenCalled();
  });
});

it('checks administrator role in addition to every termination permission and sends only ID and reason', async () => {
  permissions.add('bpm:rule:query');
  permissions.add('bpm:instance:terminate');
  const app = createApp(Terminate);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  input(host.querySelector('input')!, '701');
  input(host.querySelector('textarea')!, '  blocked  ');
  button('terminate')!.click();
  await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
  expect(client.put).not.toHaveBeenCalled();
  permissions.add('super_admin');
  client.put.mockResolvedValue({
    instanceId: '701',
    status: 'TERMINATED',
    currentStep: null,
  });
  button('terminate')!.click();
  await vi.waitFor(() =>
    expect(client.put).toHaveBeenCalledWith(
      '/bpm/instance/terminate',
      { instanceId: '701', reason: 'blocked' },
      expect.anything(),
    ),
  );
});

async function mountRule() {
  await initComponentAdapter();
  await initSetupVbenForm();
  permissions.add('bpm:rule:query');
  client.get.mockResolvedValue(rule);
  const app = createApp(RulePage);
  app.directive('loading', {});
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  await vi.waitFor(() => expect(host.textContent).toContain('employee-13'), {
    timeout: 3000,
  });
  await vi.waitFor(
    () =>
      expect(
        host.querySelector('input[placeholder="bpm.optionalThreshold"]'),
      ).not.toBeNull(),
    { timeout: 5000 },
  );
  return host;
}

it('disables the loaded rule and hides save and termination without access', async () => {
  permissions.add('bpm:instance:terminate');
  const host = await mountRule();
  expect(
    host.querySelector<HTMLInputElement>(
      'input[placeholder="bpm.optionalThreshold"]',
    )!.disabled,
  ).toBe(true);
  expect(button('save')).toBeUndefined();
  expect(button('terminate')).toBeUndefined();
});

it('locks rule saving on 1012002 until the new version is verified', async () => {
  permissions.add('bpm:rule:update');
  const host = await mountRule();
  client.put.mockRejectedValueOnce(connectionFailed);
  button('save')!.click();
  await vi.waitFor(() => expect(client.get).toHaveBeenCalledTimes(2));
  expect(host.textContent).toContain('bpm.unverified');
  expect(button('save')!.disabled).toBe(true);
  client.get.mockResolvedValue({ ...rule, version: 2 });
  button('reload')!.click();
  await vi.waitFor(() => expect(button('save')!.disabled).toBe(false));
  expect(host.textContent).not.toContain('bpm.unverified');
  expect(client.put).toHaveBeenCalledTimes(1);
});

it('sends a complete versioned rule, then blocks overwriting a concurrent change until reload', async () => {
  permissions.add('bpm:rule:update');
  const host = await mountRule();
  const threshold = host.querySelector<HTMLInputElement>(
    'input[placeholder="bpm.optionalThreshold"]',
  )!;
  expect(threshold.value).toBe('10000.00');
  input(threshold, '10000.01');
  client.put.mockRejectedValueOnce(
    new BusinessError(
      { code: 1_004_002_001, message: '', data: null, error: null },
      {},
    ),
  );
  button('save')!.click();
  await vi.waitFor(() => expect(host.textContent).toContain('bpm.conflict'));
  expect(client.put).toHaveBeenCalledWith(
    '/bpm/rule/update',
    { ...rule, thresholdFen: 1_000_001 },
    expect.objectContaining({ allowAuthReplay: false }),
  );
  expect(button('save')!.disabled).toBe(true);
  client.get.mockResolvedValue({
    ...rule,
    version: 2,
    thresholdFen: null,
    secondUserIds: [],
  });
  button('reload')!.click();
  await vi.waitFor(() => expect(threshold.value).toBe(''));
  expect(host.textContent).not.toContain('employee-13');
  expect(button('save')!.disabled).toBe(false);
});

it.each([
  ['todo', 'bpm:task:todo', '/bpm/task/todo-page', 'assignedAt'],
  ['done', 'bpm:task:done', '/bpm/task/done-page', 'handledAt'],
  ['mine', 'bpm:instance:query', '/bpm/instance/my-page', 'startedAt'],
  ['cc', 'bpm:cc:query', '/bpm/cc/my-page', 'copiedAt'],
] as const)(
  'routes %s to its personal page with the correct date and filters',
  async (kind, code, path, timeField) => {
    permissions.add(code);
    client.get.mockResolvedValue({ items: [], total: 0 });
    const props = { kind };
    const app = createApp(ApprovalList, props);
    app.provide(routeLocationKey, START_LOCATION);
    app.directive('loading', {});
    app.mount(document.createElement('div'));
    onTestFinished(() => app.unmount());
    const { gridOptions, formOptions } = grid.mock.calls[0]![0];
    expect(gridOptions.columns).toContainEqual(
      expect.objectContaining({ field: timeField }),
    );
    const filters = { entryNo: 'A-1' };
    if (kind === 'done') {
      expect(formOptions.schema[1].componentProps().options).toEqual([
        { value: 'APPROVED' },
        { value: 'REJECTED' },
      ]);
      expect(gridOptions.columns).toContainEqual(
        expect.objectContaining({ field: 'status' }),
      );
      Object.assign(filters, { taskStatus: 'APPROVED' });
    }
    if (kind === 'mine') Object.assign(filters, { status: 'RUNNING' });
    await gridOptions.proxyConfig.ajax.query(
      { page: { currentPage: 2, pageSize: 10 } },
      filters,
    );
    expect(client.get).toHaveBeenCalledWith(
      path,
      expect.objectContaining({
        params: { ...filters, page: 2, pageSize: 10 },
      }),
    );
  },
);

it.each([new Error('offline'), connectionFailed])(
  'checks the receivable after an ambiguous termination (%s) without resending',
  async (error) => {
    permissions.add('super_admin');
    permissions.add('bpm:instance:terminate');
    const host = await mountRule();
    const fields = host.querySelectorAll('input');
    input(fields[fields.length - 1]!, '701');
    input(host.querySelector('textarea')!, 'blocked');
    client.put.mockRejectedValue(error);
    button('terminate')!.click();
    await vi.waitFor(() => expect(button('check')).toBeDefined());
    expect(button('terminate')).toBeUndefined();
    const withCheck = host.querySelectorAll('input');
    input(withCheck[withCheck.length - 1]!, 'R-1');
    client.get.mockResolvedValue({
      items: [
        {
          entryNo: 'R-1',
          approvalEnabled: true,
          approvalRuleVersion: 2,
          approving: false,
          approvalInstanceId: null,
          canViewApproval: false,
        },
      ],
      total: 1,
    });
    button('check')!.click();
    await vi.waitFor(() =>
      expect(client.get).toHaveBeenLastCalledWith(
        '/crm/receivable/page',
        expect.objectContaining({
          params: { entryNo: 'R-1', page: 1, pageSize: 1 },
        }),
      ),
    );
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('bpm.released'),
    );
    expect(client.put).toHaveBeenCalledTimes(1);
    expect(button('terminate')).toBeUndefined();
  },
);
