import type { Component, Slots } from 'vue';

import type { AiChatApi } from '#/api/ai/chat';
import type { AiToolApi } from '#/api/ai/tool';

import { createApp, nextTick } from 'vue';

import { preferences, updatePreferences } from '@vben/preferences';

import { beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';
import enAi from '#/locales/langs/en-US/ai.json';
import zhAi from '#/locales/langs/zh-CN/ai.json';
import {
  useKeyFormSchema,
  useProviderFormSchema,
} from '#/views/ai/catalog/data';
import ChatPanel from '#/views/ai/chat/modules/chat-panel.vue';
import ToolPage from '#/views/ai/tool/index.vue';

const api = vi.hoisted(() => ({
  subscribe: vi.fn(),
  approveAction: vi.fn(),
  createConversation: vi.fn(),
  getAction: vi.fn(),
  getMessagePage: vi.fn(),
  getOptions: vi.fn(),
  notifyError: vi.fn(),
  getTurn: vi.fn(),
  rejectAction: vi.fn(),
  streamChat: vi.fn(),
  getCatalog: vi.fn(),
  gridRow: vi.fn<() => AiToolApi.Route>(),
  saveCatalog: vi.fn(),
  translate: vi.fn((key: string) => key),
}));
vi.mock('#/api/ai/chat', () => api);
vi.mock('#/api/ai/tool', () => api);
vi.mock('#/api/error-feedback', () => ({ notifyError: api.notifyError }));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    capture: () => ({ token: 'test', generation: 1 }),
    subscribe: api.subscribe,
  }),
}));
vi.mock('#/locales', () => ({ $t: api.translate }));
vi.mock('#/components', async () => ({
  ...(await import('#/components/description/use-description')),
  DictTag: () => null,
}));
vi.mock(
  '../../../dushan-frontend/packages/effects/access/src/index.ts',
  () => ({
    useAccess: () => ({
      hasAccessByCodes: () => true,
      hasAccessByRoles: () => true,
    }),
  }),
);
vi.mock('#/adapter/vxe-table', () => ({
  TableAction: () => null,
  useVbenVxeGrid: () => [
    (_: unknown, { slots }: { slots: Slots }) => {
      const row = api.gridRow();
      return row ? [slots.allow!({ row }), slots.route!({ row })] : null;
    },
    { query: vi.fn() },
  ],
}));
vi.mock(
  '../../../dushan-frontend/packages/effects/common-ui/src/index.ts',
  async (original) => {
    const lib =
      await original<
        typeof import('../../../dushan-frontend/packages/effects/common-ui/src/index.ts')
      >();
    const container = {
      inheritAttrs: false,
      render(this: { $slots: Slots }) {
        return [this.$slots.default?.(), this.$slots.footer?.()];
      },
    };
    return {
      ...lib,
      Page: container,
      confirm: vi.fn(),
      useVbenModal: ({
        onOpenChange,
      }: {
        onOpenChange: (value: boolean) => void;
      }) => [
        container,
        { open: () => onOpenChange(true), close: () => onOpenChange(false) },
      ],
    };
  },
);

function mount<T>(component: Component) {
  const root = document.createElement('div');
  const app = createApp(component);
  app.directive('loading', () => {});
  app.mount(root);
  onTestFinished(() => app.unmount());
  return { root, vm: app._instance!.setupState as T };
}

const conversation = { id: '21', modelId: '31', modelName: 'Demo' };
const proposal = {
  id: '32',
  state: 'pending',
  argumentHash: 'b'.repeat(64),
  summary: 'Edit',
  caution: null,
  expiresAt: '2099-12-31T12:00:00',
  routeKey: 'PUT /edit',
  targets: [],
  targetCount: 0,
  preview: [],
  errorCode: null,
  errorMessage: null,
  errorText: null,
  note: null,
};
const success = {
  ...proposal,
  state: 'succeeded',
  note: 'Check the refund record.',
};
const denied = (code: number) =>
  new BusinessError({ code, message: 'Denied', data: null, error: null }, {});
function pair(index: number, state = 'waiting') {
  return ['assistant', 'user'].map((role) => ({
    role,
    requestId: String(index).padStart(32, '0'),
    state,
    actionId: state === 'completed' ? null : proposal.id,
    errorCode: null,
    errorText: null,
    text: role === 'user' ? 'Original question' : '',
  }));
}

type Entry = AiChatApi.Message & { action?: AiChatApi.Action };
type Panel = {
  ask: (text: string, accepted: () => void) => Promise<void>;
  blocked: boolean;
  clear: () => void;
  decision: (
    item: typeof proposal,
    choice: 'approve' | 'reject',
  ) => Promise<void>;
  historyPage: () => Promise<void>;
  input: string;
  messages: Entry[];
  more: boolean;
  open: (row?: typeof conversation) => Promise<void>;
  receipt: (entry: Entry, show: boolean) => Promise<void>;
  send: () => Promise<void>;
};
async function openChat() {
  const panel = mount<Panel>(ChatPanel);
  await panel.vm.open(conversation);
  await nextTick();
  return panel;
}

beforeEach(() => {
  vi.resetAllMocks();
  api.subscribe.mockReturnValue(vi.fn());
  api.getMessagePage.mockResolvedValue({ items: pair(1), total: 2 });
  api.getOptions.mockResolvedValue({
    enabled: true,
    mode: 'read_write',
    models: [{ id: '31' }],
  });
  api.getAction.mockResolvedValue(proposal);
  api.approveAction.mockResolvedValue(success);
  api.rejectAction.mockResolvedValue({ ...proposal, state: 'rejected' });
});

it.each(['approve', 'reject'] as const)(
  'applies %s only to the historical assistant and restores input',
  async (choice) => {
    const { vm, root } = await openChat();
    expect(api.getAction).toHaveBeenCalledTimes(1);
    expect(vm.blocked).toBe(true);
    await vm.decision(proposal, choice);
    expect(vm.messages[0]!.action).toBeUndefined();
    expect(vm.messages[1]!.action?.state).toBe(
      choice === 'approve' ? 'succeeded' : 'rejected',
    );
    expect(root.textContent!.includes(success.note)).toBe(choice === 'approve');
    expect(root.querySelector('textarea')!.disabled).toBe(false);
    expect(vm.blocked).toBe(false);
  },
);
it('loads the successful receipt note when reopening an already completed turn', async () => {
  const rows = pair(1).map((row) => ({ ...row, state: 'completed' }));
  api.getMessagePage.mockResolvedValue({ items: rows, total: 2 });
  api.getAction.mockResolvedValue(success);
  const { root } = await openChat();
  expect(api.getAction).toHaveBeenCalledTimes(1);
  expect(root.textContent).toContain(success.note);
});
it('unblocks a recovered assistant even when its question still has the unknown state', async () => {
  api.getMessagePage.mockResolvedValue({ items: pair(1, 'unknown'), total: 2 });
  api.getAction.mockResolvedValue(success);
  const { vm, root } = await openChat();
  expect(vm.blocked).toBe(true);
  await vm.receipt(vm.messages[1]!, false);
  expect(vm.messages[0]!.action).toBeUndefined();
  expect(root.textContent).toContain(success.note);
  expect(vm.blocked).toBe(false);
});
function useLabels(labels: typeof zhAi) {
  api.translate.mockImplementation((key, args?: number[]) => {
    const label = labels[key.slice(3) as keyof typeof labels];
    if (typeof label !== 'string') return key;
    return args ? label.replace('{0}', String(args[0])) : label;
  });
}

it('shows the record and changed fields before opening approval, with unchanged writes visible', async () => {
  useLabels(zhAi);
  const id = '790864656264368128';
  const name = '提示词设计与案例拆解';
  const preview = [
    {
      field: 'body.id',
      label: '编号',
      value: id,
      valueText: null,
      currentText: null,
      technical: true,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.version',
      label: '版本',
      value: '3',
      valueText: null,
      currentText: null,
      technical: true,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.name',
      label: '名称',
      value: JSON.stringify(name),
      valueText: null,
      currentText: name,
      technical: false,
      unchanged: true,
      references: [],
    },
    {
      field: 'body.status',
      label: '状态',
      value: '0',
      valueText: '关闭',
      currentText: '开启',
      technical: false,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.sort',
      label: '排序',
      value: '0',
      valueText: null,
      currentText: '0',
      technical: false,
      unchanged: true,
      references: [],
    },
  ];
  api.getAction.mockResolvedValue({
    ...proposal,
    summary: '商品上下架',
    targets: [{ label: '编号', id, name }],
    targetCount: 1,
    preview,
  });
  const { vm, root } = await openChat();
  const card = root.querySelectorAll('article')[1]!;
  expect(card.textContent).toContain('商品上下架');
  expect(card.textContent).toContain('改动对象：' + name);
  expect(card.textContent).toContain('开启 → 关闭');
  expect(card.textContent).toContain(id);
  expect(card.textContent).not.toMatch(/编号|版本/);
  expect(card.textContent).toContain('会改的内容');
  expect(card.textContent).toContain('没有变化、会一起写入的内容');
  expect(card.textContent).toContain(
    '批准后会按这里的值写入。如果别人刚改过，会被覆盖。',
  );
  expect(card.textContent).toMatch(/会一起写入的内容.*名称.*排序/s);
  await vm.receipt(vm.messages[1]!, true);
  await nextTick();
  const technical = root.querySelector('.el-collapse')!;
  const dialog = technical.parentElement!;
  expect(dialog.textContent).toMatch(/^改动对象：提示词设计与案例拆解/);
  expect(dialog.textContent).toContain('开启 → 关闭');
  expect(technical.textContent).toContain('技术信息');
  expect(technical.textContent).toContain(id);
  expect(technical.textContent).toContain('版本');
  expect(technical.textContent).toContain('排序');
  expect(dialog.textContent).toMatch(
    /会改的内容.*开启 → 关闭.*会一起写入的内容.*排序.*技术信息/s,
  );
  expect(technical.querySelector('[aria-expanded="false"]')).toBeTruthy();
  expect(api.getAction).toHaveBeenCalledTimes(2);
});

it('keeps associations in the changes and reserves the warning for missing targets', async () => {
  useLabels(zhAi);
  const preview = [
    {
      field: 'body.deptId',
      label: '部门',
      value: '"3"',
      valueText: '新部门',
      currentText: '旧部门',
      technical: false,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.roleIds',
      label: '角色',
      value: '["4","5"]',
      valueText: '主管、#5（未查到名称）',
      currentText: null,
      technical: false,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.teamId',
      label: '小组',
      value: '"6"',
      valueText: '原小组',
      currentText: '原小组',
      technical: false,
      unchanged: true,
      references: [],
    },
    {
      field: 'body.clientId',
      label: '客户端',
      value: '"app-demo"',
      valueText: null,
      currentText: null,
      technical: false,
      unchanged: false,
      references: [],
    },
    ...['requestId', 'requestKey'].map((field) => ({
      field: 'body.' + field,
      label: field,
      value: JSON.stringify('9abf'.repeat(8)),
      valueText: null,
      currentText: null,
      technical: true,
      unchanged: false,
      references: [],
    })),
  ];
  api.getAction.mockResolvedValue({
    ...proposal,
    targets: [{ label: '编号', id: '83001', name: '渡山销售' }],
    targetCount: 1,
    preview,
  });
  const { root, vm } = await openChat();
  await vm.receipt(vm.messages[1]!, true);
  await nextTick();
  const card = root.querySelectorAll('article')[1]!;
  const technical = root.querySelector('.el-collapse')!;
  const dialog = technical.parentElement!;
  for (const area of [card, dialog]) {
    expect(area.querySelector('.text-base.font-semibold')!.textContent).toBe(
      '改动对象：渡山销售83001',
    );
    expect(area.textContent).toContain('旧部门 → 新部门');
    expect(area.textContent).toContain('主管、#5（未查到名称）');
    expect(area.textContent).toContain('app-demo');
    expect(area.textContent).not.toContain(zhAi.missingTargetName);
  }
  expect(card.textContent).not.toMatch(/requestId|requestKey/);
  expect(card.textContent).toMatch(/会一起写入的内容.*原小组/s);
  expect(technical.textContent).toContain('requestId');
  expect(technical.textContent).toContain('requestKey');
  expect(dialog.textContent).toContain('批准后立即生效');
  expect(dialog.textContent).toContain('拿不准就先重新查询');
});

it.each([zhAi, enAi])(
  'lists multiple records and warns about a missing name in $group',
  async (labels) => {
    useLabels(labels);
    const targets = Array.from({ length: 23 }, (_, index) => ({
      label: 'ID',
      id: String(8000 + index),
      name: index === 1 ? null : 'Item-' + index,
    }));
    api.getAction.mockResolvedValue({ ...proposal, targetCount: 23, targets });
    const { vm, root } = await openChat();
    await vm.receipt(vm.messages[1]!, true);
    await nextTick();
    const card = root.querySelectorAll('article')[1]!;
    const dialog = root.querySelector('.el-collapse')!.parentElement!;
    expect(dialog.textContent).toContain(labels.verifyTarget);
    expect(card.textContent).not.toContain('Item-20');
    const technical = root.querySelector('.el-collapse')!;
    (technical.querySelector('[aria-expanded="false"]') as HTMLElement).click();
    await nextTick();
    expect(technical.textContent).toMatch(
      /Item-20.*8020.*Item-21.*8021.*Item-22.*8022/s,
    );
    for (const area of [card, dialog]) {
      expect(area.textContent).toContain(labels.changeTargets);
      expect(area.textContent).toContain('Item-0');
      expect(area.textContent).toContain('8001');
      expect(area.textContent).toContain('Item-19');
      expect(area.textContent).toContain(
        labels.targetTotal.replace('{0}', '3'),
      );
      expect(area.querySelector('.el-alert--warning')!.textContent).toContain(
        labels.missingTargetName,
      );
    }
  },
);

it.each([zhAi, enAi])(
  'shows same-name transfers, every role and the nickname to be rewritten in $group',
  async (labels) => {
    useLabels(labels);
    const roles = Array.from({ length: 21 }, (_, i) => ({
      id: String(101 + i),
      label: 'Role',
      name: 'Role-' + (i + 1),
    }));
    const preview = [
      {
        field: 'body.nickname',
        label: 'Nickname',
        value: '"渡山销售"',
        valueText: null,
        currentText: '渡山销售',
        technical: false,
        unchanged: true,
        references: [],
      },
      {
        field: 'body.deptId',
        label: 'Dept',
        value: '"301"',
        valueText: '销售部 (#301)',
        currentText: '销售部 (#201)',
        technical: false,
        unchanged: false,
        references: [],
      },
      {
        field: 'body.roleIds',
        label: 'Role',
        value: JSON.stringify(roles.map((role) => role.id)),
        valueText:
          roles
            .slice(0, 20)
            .map((role) => role.name)
            .join(', ') +
          ' ' +
          (labels === zhAi ? '共 21 项' : '21 items in total'),
        currentText: null,
        technical: false,
        unchanged: false,
        references: roles,
      },
    ];
    api.getAction.mockResolvedValue({ ...proposal, preview });
    const { root, vm } = await openChat();
    await vm.receipt(vm.messages[1]!, true);
    await nextTick();
    const card = root.querySelectorAll('article')[1]!;
    const technical = root.querySelector('.el-collapse')!;
    const dialog = technical.parentElement!;
    for (const area of [card, dialog]) {
      const text = area.textContent!;
      expect(text).toContain(labels.willChange);
      expect(text).toContain('销售部 (#201) → 销售部 (#301)');
      expect(text.indexOf('Dept')).toBeLessThan(
        text.indexOf(labels.unchangedWrites),
      );
      expect(text.indexOf('Nickname')).toBeGreaterThan(
        text.indexOf(labels.unchangedWrites),
      );
      expect(text).toContain(labels.overwriteWarning);
      expect(text).toContain(
        labels === zhAi ? '共 21 项' : '21 items in total',
      );
    }
    expect(card.textContent).not.toContain('Role-21');
    (technical.querySelector('[aria-expanded="false"]') as HTMLElement).click();
    await nextTick();
    expect(technical.textContent).toMatch(
      /Role-1.*101.*Role-20.*120.*Role-21.*121/s,
    );
  },
);

it('shows distinct markers for null and empty text, leaving literal text and the command intact', async () => {
  const values = [
    'null',
    '""',
    '"ai.clearValue"',
    '"ai.emptyText"',
    '"8"',
    '8',
    '1',
  ];
  const preview = values.map((value, i) => ({
    field: 'body.' + i,
    label: 'Name ' + i,
    value,
    valueText: i === 6 ? 'Enabled' : null,
    currentText: null,
    technical: false,
    unchanged: false,
    references: [],
  }));
  api.getAction.mockResolvedValue({ ...proposal, preview });
  const { vm, root } = await openChat();
  await vm.receipt(vm.messages[1]!, true);
  await nextTick();
  const dialog = root.querySelector('.el-collapse')!.parentElement!;
  expect(
    [...dialog.querySelectorAll('.el-tag--info em.italic')].map(
      (n) => n.textContent,
    ),
  ).toEqual(['ai.clearValue', 'ai.emptyText']);
  expect(
    [...dialog.querySelectorAll('span.whitespace-pre-wrap')].map(
      (n) => n.textContent,
    ),
  ).toEqual(['ai.clearValue', 'ai.emptyText', '8', '8', 'Enabled']);
  expect(preview.map((p) => p.value)).toEqual(values);
  await vm.decision(proposal, 'approve');
  expect(api.approveAction.mock.calls[0]![0]).toEqual({
    id: proposal.id,
    argumentHash: proposal.argumentHash,
    decision: 'approve',
  });
});
it.each([1_009_003_004, 1_009_003_005, 1_004_007])(
  'allows rejection after a blocked approval (%i) and pending receipt',
  async (code) => {
    api.approveAction.mockRejectedValue(denied(code));
    const { vm, root } = await openChat();
    await vm.decision(proposal, 'approve');
    await vm.receipt(vm.messages[1]!, true);
    expect(root.textContent).toContain('ai.reject');
    expect(root.textContent).not.toContain('ai.approve');
    await vm.decision(proposal, 'approve');
    await vm.decision(proposal, 'reject');
    expect(api.approveAction).toHaveBeenCalledTimes(1);
    expect(api.rejectAction).toHaveBeenCalledTimes(1);
    expect(vm.blocked).toBe(false);
  },
);
it.each([new Error('offline'), denied(1_022_004), denied(1_009_005_004)])(
  'only reads after an uncertain decision (%s)',
  async (error) => {
    api.approveAction.mockRejectedValue(error);
    const { vm } = await openChat();
    await vm.decision(proposal, 'approve');
    await vm.receipt(vm.messages[1]!, true);
    expect(vm.messages[1]!.state).toBe('unknown');
    await vm.decision(proposal, 'reject');
    expect(api.rejectAction).not.toHaveBeenCalled();
    expect(vm.blocked).toBe(true);
    api.getAction.mockResolvedValue(success);
    await vm.receipt(vm.messages[1]!, false);
    expect(vm.blocked).toBe(false);
  },
);
it.each([
  {
    labels: zhAi,
    config: '基础设施 → 配置管理',
    setting: '启用 AI',
    catalog: 'AI 助手 → 供应商与模型',
  },
  {
    labels: enAi,
    config: 'Infrastructure → Configuration',
    setting: 'ai.enabled',
    catalog: 'AI assistant → Providers and models',
  },
])(
  'distinguishes a disabled assistant, missing models and a retired selection in $labels.group',
  async ({ labels, config, setting, catalog }) => {
    useLabels(labels);
    const { root, vm } = mount<Panel>(ChatPanel);
    api.getOptions.mockResolvedValue({
      enabled: false,
      mode: 'read_only',
      models: [],
    });
    await vm.open();
    await nextTick();
    expect(root.textContent).toContain(config);
    expect(root.textContent).toContain(setting);
    expect(root.textContent).not.toContain(catalog);
    expect(vm.blocked).toBe(true);
    api.getOptions.mockResolvedValue({
      enabled: true,
      mode: 'read_only',
      models: [],
    });
    await vm.open();
    await nextTick();
    expect(root.textContent).toContain(catalog);
    expect(root.textContent).not.toContain(config);
    expect(vm.blocked).toBe(true);
    api.getMessagePage.mockResolvedValue({
      items: pair(1, 'completed'),
      total: 2,
    });
    await vm.open(conversation);
    await nextTick();
    expect(root.textContent).toContain(labels.disabled);
    expect(root.textContent).not.toContain(labels.noModels);
    expect(root.textContent).toContain('Original question');
    expect(vm.blocked).toBe(true);
  },
);

it.each([zhAi, enAi])(
  'explains how to load the module for this deployment in $group',
  async (labels) => {
    useLabels(labels);
    api.getOptions.mockRejectedValue(denied(404));
    const { root, vm } = mount<Panel>(ChatPanel);
    await vm.open();
    await nextTick();
    const hint = root.querySelector('.el-alert--info')!.textContent!;
    expect(hint).toContain(labels.moduleDisabledHint);
    expect(hint).toMatch(
      /当前部署没有加载 AI 模块|This deployment has not loaded the AI module/,
    );
    expect(hint).toContain('AGENTS.md');
    expect(hint).not.toMatch(/默认|by default/);
  },
);

it('opens a fresh conversation for a home question, even after viewing a proposal', async () => {
  const { vm } = await openChat();
  api.createConversation.mockResolvedValue('72');
  api.streamChat.mockRejectedValue(denied(503));
  await vm.ask('New question', vi.fn());
  expect(api.createConversation).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ modelId: '31' }),
    expect.anything(),
  );
  expect(api.streamChat).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ conversationId: '72', text: 'New question' }),
    expect.anything(),
    expect.any(Function),
    expect.anything(),
  );
  expect(vm.messages).toHaveLength(2);
  expect(vm.input).toBe('');
});

it('keeps the accepted draft on model refresh and waits for manual send', async () => {
  api.getOptions.mockRejectedValueOnce(denied(503));
  const { root, vm } = mount<Panel>(ChatPanel);
  const accepted = vi.fn(() => expect(vm.input).toBe('hello'));
  await vm.ask('hello', accepted);
  await nextTick();
  expect(vm.input).toBe('hello');
  const refresh = [...root.querySelectorAll('button')].find((b) =>
    b.textContent?.includes('ai.refresh'),
  )!;
  refresh.click();
  await vi.waitFor(() => expect(root.textContent).not.toContain('ai.refresh'));
  expect(root.querySelector('textarea')!.value).toBe('hello');
  expect(accepted).toHaveBeenCalledOnce();
  expect(api.createConversation).not.toHaveBeenCalled();
  expect(api.streamChat).not.toHaveBeenCalled();
  api.createConversation.mockResolvedValue('72');
  api.streamChat.mockRejectedValue(denied(503));
  await vm.send();
  expect(api.streamChat).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ text: 'hello' }),
    expect.anything(),
    expect.any(Function),
    expect.anything(),
  );
});

it('discards a draft when the account changes during model refresh', async () => {
  api.getOptions
    .mockRejectedValueOnce(denied(503))
    .mockResolvedValueOnce({ enabled: true, mode: 'read_only', models: [] });
  const { vm } = mount<Panel>(ChatPanel);
  await vm.ask('Private', vi.fn());
  const refresh = vm.open();
  expect(vm.input).toBe('Private');
  api.subscribe.mock.calls[0][0]({ generation: 2 }, { generation: 1 });
  await refresh;
  expect(vm.input).toBe('');
  expect(api.createConversation).not.toHaveBeenCalled();
});

it('keeps a home question when there is no model to send it to', async () => {
  api.getOptions.mockResolvedValue({ enabled: true, models: [] });
  const { root, vm } = mount<Panel>(ChatPanel);
  await vm.ask('Keep me', vi.fn());
  expect(root.querySelector('textarea')!.value).toBe('Keep me');
  expect(root.textContent).toContain('ai.noModels');
  expect(api.createConversation).not.toHaveBeenCalled();
});

it('never sends or restores a home question after the drawer closes', async () => {
  api.getOptions.mockResolvedValueOnce({
    enabled: true,
    mode: 'read_only',
    models: [{ id: '31', name: 'Demo', providerName: 'Demo' }],
  });
  const { vm } = mount<Panel>(ChatPanel);
  const sending = vm.ask('Cancelled', vi.fn());
  vm.clear();
  await sending;
  expect(vm.input).toBe('');
  expect(api.createConversation).not.toHaveBeenCalled();
});

it('explains a disabled AI module without a toast, refresh or example', async () => {
  api.getOptions.mockRejectedValue(denied(404));
  const { root, vm } = mount<Panel>(ChatPanel);
  await vm.ask('Question', vi.fn());
  await nextTick();
  expect(root.querySelector('textarea')!.value).toBe('Question');
  expect(api.getOptions).toHaveBeenCalledWith(
    expect.objectContaining({ errorMessageMode: 'form' }),
  );
  expect(api.notifyError).not.toHaveBeenCalled();
  const alert = root.querySelector('.el-alert--info')!;
  expect(alert.textContent).toContain('ai.moduleDisabled');
  expect(alert.textContent).toContain('ai.moduleDisabledHint');
  expect(root.textContent).not.toContain('ai.loadFailed');
  expect(root.textContent).not.toContain('ai.refresh');
  expect(root.textContent).not.toContain('ai.startHint');
  expect(root.querySelector('textarea')!.disabled).toBe(true);
  const send = [...root.querySelectorAll('button')].find(
    (button) => button.textContent === 'ai.send',
  );
  expect(send!.disabled).toBe(true);
});
it('keeps the failure message and retry for other options errors', async () => {
  const failure = denied(500);
  api.getOptions.mockRejectedValue(failure);
  const { root, vm } = mount<Panel>(ChatPanel);
  await vm.open();
  await nextTick();
  expect(api.notifyError).toHaveBeenCalledWith(failure);
  expect(root.textContent).toContain('ai.loadFailed');
  expect(root.textContent).toContain('ai.refresh');
  expect(root.textContent).not.toContain('ai.moduleDisabled');
});
it('loads history before invalid settings and preserves review and rejection', async () => {
  api.getOptions.mockRejectedValue(denied(1_009_006_000));
  const { vm, root } = await openChat();
  expect(api.getMessagePage).toHaveBeenCalledBefore(api.getOptions);
  expect(root.textContent).toContain('Original question');
  await vm.receipt(vm.messages[1]!, true);
  expect(root.textContent).not.toContain('ai.approve');
  await vm.decision(proposal, 'approve');
  expect(api.approveAction).not.toHaveBeenCalled();
  await vm.decision(proposal, 'reject');
  expect(api.rejectAction).toHaveBeenCalledTimes(1);
  expect(vm.blocked).toBe(true);
});
it('loads all 62 messages when a new turn shifts offset pages', async () => {
  const rows = Array.from({ length: 30 }, (_, i) =>
    pair(30 - i, 'completed'),
  ).flat();
  api.getMessagePage
    .mockResolvedValueOnce({ items: rows.slice(0, 30), total: 60 })
    .mockResolvedValueOnce({ items: rows.slice(28, 58), total: 62 })
    .mockResolvedValueOnce({ items: rows.slice(58), total: 62 });
  const { vm } = await openChat();
  vm.messages.push(...(pair(31, 'completed').toReversed() as Entry[]));
  await vm.historyPage();
  expect(vm.more).toBe(true);
  await vm.historyPage();
  expect(vm.more).toBe(false);
  expect(vm.messages.map((m) => [m.requestId, m.role])).toEqual(
    [...pair(31, 'completed'), ...rows]
      .toReversed()
      .map((m) => [m.requestId, m.role]),
  );
});
it.each([true, false])(
  'only keeps final model text after a read (completed: %s)',
  async (completed) => {
    api.getMessagePage.mockResolvedValue({ items: [], total: 0 });
    api.streamChat.mockImplementation(
      (
        { requestId }: AiChatApi.ChatSend,
        _signal: AbortSignal,
        push: (chunk: string) => void,
      ) => {
        let seq = 0;
        const frame = (type: string, data: object) => {
          seq++;
          push(
            'event: ' +
              type +
              '\ndata: ' +
              JSON.stringify({ v: 1, seq, requestId, type, data }) +
              '\nid: ' +
              seq +
              '\n\n',
          );
        };
        const usage = { meter: 'actual', inputTokens: 4, outputTokens: 3 };
        frame('start', { conversationId: '21', messageId: '51' });
        frame('delta', { text: 'Temporary plan' });
        frame('usage', { ...usage, step: 1 });
        frame('tool_start', { callId: '1', routeKey: 'GET /read' });
        if (completed) frame('tool_end', { callId: '1', truncated: false });
        frame('delta', { text: 'Final ' });
        frame('delta', { text: 'answer' });
        frame('usage', { ...usage, step: 2 });
        frame('done', { state: 'completed' });
      },
    );
    const { vm, root } = await openChat();
    vm.input = 'Look up';
    await vm.send();
    expect(api.getTurn).not.toHaveBeenCalled();
    expect(vm.messages.at(-1)).toMatchObject({
      text: 'Final answer',
      state: 'completed',
    });
    expect(root.textContent!.includes('ai.readMissed')).toBe(!completed);
  },
);
it.each(['Edit role', null])(
  'localizes the route, checkbox and risk title with nameEn %s',
  async (nameEn) => {
    const previous = preferences.app.locale;
    onTestFinished(() => updatePreferences({ app: { locale: previous } }));
    const row = {
      routeKey: 'PUT /role/update',
      summary: '更新角色',
      nameEn,
      module: 'system',
      effect: 'write',
      advice: 'not_recommended',
      evaluated: true,
      permissions: [],
      roles: [],
      scopes: [],
      definitionHash: 'abc',
      selectableFields: ['id'],
    } as AiToolApi.Route;
    api.gridRow.mockReturnValue(row);
    api.getCatalog.mockResolvedValue({
      mode: 'read_write',
      routes: [row],
      grants: [{ ...row, resultFields: ['id'] }],
    });
    const { root } = mount(ToolPage);
    await nextTick();
    for (const [locale, expected] of [
      ['zh-CN', '更新角色'],
      ['en-US', nameEn ?? '更新角色'],
    ] as const) {
      updatePreferences({ app: { locale } });
      await nextTick();
      expect(root.querySelector('.space-y-1 .font-medium')?.textContent).toBe(
        expected,
      );
      expect(
        root.querySelector('[aria-label="' + expected + '"]'),
      ).toBeTruthy();
      expect(
        root.querySelector('section > span.text-base')?.textContent,
      ).toContain(expected);
    }
  },
);
it('separates saved and editable fields before a failed catalog refresh', async () => {
  const row = {
    routeKey: 'GET /read',
    advice: 'recommended',
    definitionHash: 'abc',
    evaluated: true,
    selectableFields: ['id', 'name'],
    initialFields: ['id', 'name'],
    module: 'system',
    effect: 'read',
  } as AiToolApi.Route;
  api.getCatalog
    .mockResolvedValueOnce({
      version: 1,
      mode: 'read_only',
      routes: [row],
      grants: [],
    })
    .mockRejectedValueOnce(new Error('offline'));
  const { vm } = mount<{
    field: (row: AiToolApi.Route, name: string, value: boolean) => void;
    save: (keys: string[]) => Promise<void>;
    summary: { changes: unknown[] };
    toggle: (row: AiToolApi.Route, value: boolean) => void;
  }>(ToolPage);
  await nextTick();
  vm.toggle(row, true);
  await expect(vm.save([])).rejects.toThrow('offline');
  expect(api.saveCatalog).toHaveBeenCalledTimes(1);
  vm.field(row, 'name', false);
  expect(vm.summary.changes).toMatchObject([
    { before: ['id', 'name'], after: ['id'] },
  ]);
});
it('validates provider keys unchanged on create and rotation', () => {
  for (const schema of [useProviderFormSchema([], false), useKeyFormSchema()]) {
    const key = schema.find((field) => field.fieldName === 'apiKey')!.rules as {
      safeParse: (value: string) => { data?: string; success: boolean };
    };
    for (const value of ['x', '! ~', 'a  b', 'A'.repeat(2048)])
      expect(key.safeParse(value).data).toBe(value);
    for (const value of [
      '',
      ' ',
      ' a',
      'a ',
      '密钥',
      'a\nb',
      'a\tb',
      'a\u007F',
      'x'.repeat(2049),
    ])
      expect(key.safeParse(value).success).toBe(false);
  }
});

it('uses the server technical flag and distinguishes unset from clearing a field', async () => {
  useLabels(zhAi);
  const preview = [
    {
      field: 'body.authorizationRevision',
      label: '授权基线版本',
      value: '7',
      valueText: null,
      currentText: null,
      technical: true,
      unchanged: false,
      references: [],
    },
    {
      field: 'body.birthday',
      label: '出生日期',
      value: 'null',
      valueText: '未填写',
      currentText: '未填写',
      technical: false,
      unchanged: true,
      references: [],
    },
    {
      field: 'body.mark',
      label: '会员备注',
      value: 'null',
      valueText: '清空',
      currentText: '曾经填写',
      technical: false,
      unchanged: false,
      references: [],
    },
  ];
  api.getAction.mockResolvedValue({ ...proposal, preview });
  const { root, vm } = await openChat();
  const card = root.querySelectorAll('article')[1]!;
  expect(card.textContent).not.toContain('授权基线版本');
  expect(card.textContent).toContain('曾经填写 → 清空');
  expect(card.textContent).toContain('未填写');
  await vm.receipt(vm.messages[1]!, true);
  await nextTick();
  expect(root.querySelector('.el-collapse')!.textContent).toContain(
    '授权基线版本',
  );
});

it('renders item differences directly and keeps nested IDs in technical details', async () => {
  useLabels(zhAi);
  const currentText = null;
  const valueText = '标准版：价格 169.00 元 → 199.00 元\n其余 1 项没有变化';
  const preview = [
    {
      field: 'body.skus',
      label: '商品规格',
      value: '[{"id":"3729","priceFen":19900},{"id":"3730","priceFen":23900}]',
      valueText,
      currentText,
      technical: false,
      unchanged: false,
      references: [],
    },
  ];
  api.getAction.mockResolvedValue({ ...proposal, preview });
  const { root, vm } = await openChat();
  const card = root.querySelectorAll('article')[1]!;
  expect(card.textContent).toContain(valueText);
  expect(card.textContent).not.toContain('3729');
  await vm.receipt(vm.messages[1]!, true);
  await nextTick();
  expect(root.querySelector('.el-collapse')!.textContent).toContain('3729');
});

it('shows when the old object was unread and the full replacement must be checked', async () => {
  useLabels(zhAi);
  const preview = [
    {
      field: 'body.skus',
      label: '商品规格',
      value: '[{"id":"89","priceFen":12900}]',
      valueText: '第 1 项：价格 129.00 元',
      currentText: 'AI 没有读到原来的内容',
      technical: false,
      unchanged: false,
      references: [],
    },
  ];
  api.getAction.mockResolvedValue({ ...proposal, preview });
  const { root } = await openChat();
  expect(root.querySelectorAll('article')[1]!.textContent).toContain(
    'AI 没有读到原来的内容 → 第 1 项：价格 129.00 元',
  );
});

it.each([
  ['zh', zhAi],
  ['en', enAi],
] as const)(
  'explains failure before the muted code in a failed chat (%s)',
  async (locale, labels) => {
    useLabels(labels);
    const items = pair(1, 'failed').map((row) => ({
      ...row,
      actionId: null,
      errorCode: 1_022_014,
      errorText: null,
    }));
    api.getMessagePage.mockResolvedValue({ items, total: 2 });
    const { root } = await openChat();
    const expected =
      locale === 'zh'
        ? '处理时出了点问题，请稍后再试'
        : 'Something went wrong. Please try again later.';
    expect(root.textContent).toContain(expected);
    expect(root.textContent!.indexOf(expected)).toBeLessThan(
      root.textContent!.indexOf('1022014'),
    );
    expect(root.querySelector('.el-tag--danger')?.textContent).toContain(
      labels.failed,
    );
    expect(
      [...root.querySelectorAll('.text-muted-foreground.text-xs')].some(
        (element) => element.textContent?.includes('1022014'),
      ),
    ).toBe(true);
  },
);
it('shows the translated receipt first and preserves a specific public message when needed', async () => {
  const reason = 'Only drafts can be edited.';
  api.getAction.mockResolvedValue({
    ...proposal,
    state: 'failed',
    errorCode: 123,
    errorText: reason,
  });
  const { root } = await openChat();
  expect(root.textContent).toContain(reason);
  expect(root.textContent!.indexOf(reason)).toBeLessThan(
    root.textContent!.indexOf('123'),
  );
  api.getAction.mockResolvedValue({
    ...proposal,
    state: 'failed',
    errorCode: 123,
    errorText: reason,
    errorMessage: '已发布的公告不能编辑',
  });
  const next = await openChat();
  expect(next.root.textContent).toContain(reason);
  expect(next.root.textContent).not.toContain('已发布的公告不能编辑');
  api.getAction.mockResolvedValue({
    ...proposal,
    state: 'failed',
    errorCode: 123,
    errorText: null,
    errorMessage: 'More specific public reason',
  });
  const detail = await openChat();
  expect(detail.root.textContent).not.toContain('ai.failureHint');
  expect(detail.root.textContent).toContain('More specific public reason');
  api.getAction.mockResolvedValue({
    ...proposal,
    state: 'failed',
    errorCode: 123,
  });
  const fallback = await openChat();
  expect(fallback.root.textContent).toContain('ai.failureHint');
});

it('shows a live stream failure without a recovery request', async () => {
  api.getMessagePage.mockResolvedValue({ items: [], total: 0 });
  const errorText = 'Check the model name.';
  api.streamChat.mockImplementation(
    (
      { requestId }: AiChatApi.ChatSend,
      _signal: AbortSignal,
      push: (chunk: string) => void,
    ) => {
      const send = (seq: number, type: string, data: object) => {
        const payload = JSON.stringify({ v: 1, seq, requestId, type, data });
        push(`event: ${type}\ndata: ${payload}\nid: ${seq}\n\n`);
      };
      send(1, 'start', { conversationId: '21', messageId: '51' });
      send(2, 'error', { state: 'failed', code: 1_022_016, errorText });
    },
  );
  const { vm, root } = await openChat();
  vm.input = 'Look up';
  await vm.send();
  expect(api.getTurn).not.toHaveBeenCalled();
  expect(root.textContent).toContain(errorText);
  expect(root.textContent).toContain('1022016');
});

it.each([zhAi, enAi])(
  'uses the caution only as the confirmation alert title in $group',
  async (labels) => {
    useLabels(labels);
    const caution =
      labels === zhAi ? '会整体替换权限。' : 'This replaces all permissions.';
    api.getAction.mockResolvedValue({ ...proposal, caution });
    const { vm, root } = await openChat();
    expect(root.querySelectorAll('article')[1]!.textContent).not.toContain(
      caution,
    );
    await vm.receipt(vm.messages[1]!, true);
    await nextTick();
    const warning = root.querySelector('.el-alert--warning')!;
    expect(warning.querySelector('.el-alert__title')?.textContent).toBe(
      caution,
    );
    expect(warning.querySelector('.el-alert__description')?.textContent).toBe(
      labels.verifyTarget,
    );
  },
);
