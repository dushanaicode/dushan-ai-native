import { createApp, defineComponent, h, nextTick } from 'vue';

import {
  afterAll,
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import OnlineDevices from '#/views/_core/profile/modules/online-devices.vue';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const stubs = vi.hoisted(() => ({
  confirm: vi.fn(),
  getUserOnlineDevices: vi.fn(),
  handleError: vi.fn(),
  kickoutOnlineDevice: vi.fn(),
  messageSuccess: vi.fn(),
  reload: vi.fn(),
  rows: [] as Record<string, unknown>[],
}));

vi.mock('../../dushan-frontend/packages/effects/common-ui/src/index', () => ({
  confirm: stubs.confirm,
}));
vi.mock('@vben/utils', () => ({
  formatDateTime: (value?: null | string) => value ?? '',
}));
vi.mock('#/api/core/profile', () => ({
  getUserOnlineDevices: stubs.getUserOnlineDevices,
  kickoutOnlineDevice: stubs.kickoutOnlineDevice,
}));
vi.mock('#/locales', () => ({
  $t: (key: string, args: string[] = []) => [key, ...args].join(' '),
}));
vi.mock('element-plus', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  return {
    ElBadge: def({
      name: 'MockElBadge',
      props: ['type', 'value'],
      setup(props) {
        return () => create('span', { class: 'mock-badge' }, String(props.value ?? ''));
      },
    }),
    ElButton: def({
      name: 'MockElButton',
      props: ['link', 'type'],
      emits: ['click'],
      setup(_props, { emit, slots }) {
        return () =>
          create(
            'button',
            { onClick: () => emit('click'), type: 'button' },
            slots.default?.(),
          );
      },
    }),
    ElMessage: { success: stubs.messageSuccess },
  };
});
vi.mock('#/adapter/vxe-table', () => ({
  useVbenVxeGrid: (options: { gridOptions?: { columns?: any[] } }) => {
    const columns = options.gridOptions?.columns ?? [];
    const Grid = defineComponent({
      name: 'MockOnlineDevicesGrid',
      setup() {
        return () =>
          h(
            'div',
            { class: 'mock-online-devices-grid' },
            stubs.rows.map((row) =>
              h(
                'div',
                { class: 'mock-device-row', 'data-token-id': String(row.tokenId) },
                columns.map((column, index) => {
                  const slot = column.slots?.default;
                  return h(
                    'div',
                    { class: `mock-col-${column.field ?? index}` },
                    slot ? [slot({ row })] : '',
                  );
                }),
              ),
            ),
          );
      },
    });
    return [Grid, { reload: stubs.reload }];
  },
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.resetAllMocks();
  stubs.rows = [];
  stubs.confirm.mockResolvedValue(undefined);
  stubs.getUserOnlineDevices.mockResolvedValue([]);
  stubs.kickoutOnlineDevice.mockResolvedValue(true);
  stubs.reload.mockResolvedValue(undefined);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountOnlineDevices(onError?: (error: unknown) => void) {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(OnlineDevices);
  if (onError) app.config.errorHandler = onError;
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await nextTick();
  return host;
}

describe('个人中心在线设备页', () => {
  it('设备名为空时在列表里显示未知设备，非空时正常显示设备名', async () => {
    stubs.rows = [
      {
        browser: null,
        deviceName: null,
        ipAddress: '127.0.0.1',
        isCurrent: false,
        loginLocation: null,
        loginTime: '2026-01-01T10:00:00Z',
        online: true,
        os: null,
        tokenId: 'tok-null',
      },
      {
        browser: null,
        deviceName: '   ',
        ipAddress: '127.0.0.3',
        isCurrent: false,
        loginLocation: null,
        loginTime: '2026-01-01T09:00:00Z',
        online: false,
        os: null,
        tokenId: 'tok-blank',
      },
      {
        browser: 'DushanDeskBase 0.1.0',
        deviceName: 'DushanDeskBase · Windows 10',
        ipAddress: '127.0.0.2',
        isCurrent: true,
        loginLocation: '内网IP',
        loginTime: '2026-01-01T11:00:00Z',
        online: true,
        os: 'Windows 10',
        tokenId: 'tok-known',
      },
    ];

    const host = await mountOnlineDevices();
    expect(
      host
        .querySelector('[data-token-id="tok-null"] .mock-col-deviceName')
        ?.textContent?.trim(),
    ).toBe('page.profile.unknownDevice');
    expect(
      host
        .querySelector('[data-token-id="tok-blank"] .mock-col-deviceName')
        ?.textContent?.trim(),
    ).toBe('page.profile.unknownDevice');
    expect(
      host.querySelector('[data-token-id="tok-known"] .mock-col-deviceName')
        ?.textContent,
    ).toContain('DushanDeskBase · Windows 10');
  });

  it('取消下线确认不会踢出设备、提示成功或触发 Vue 错误处理', async () => {
    stubs.rows = [{ isCurrent: false, online: true, tokenId: 'device' }];
    stubs.confirm.mockRejectedValueOnce(new Error('dialog cancelled'));
    const host = await mountOnlineDevices(stubs.handleError);
    host
      .querySelector<HTMLButtonElement>('[data-token-id="device"] button')!
      .click();
    await vi.dynamicImportSettled();
    expect(stubs.confirm).toHaveBeenCalledOnce();
    expect(stubs.kickoutOnlineDevice).not.toHaveBeenCalled();
    expect(stubs.messageSuccess).not.toHaveBeenCalled();
    expect(stubs.reload).not.toHaveBeenCalled();
    expect(stubs.handleError).not.toHaveBeenCalled();
  }, 5000);

  it('设备名为空时在踢出确认框里也显示未知设备', async () => {
    stubs.rows = [
      {
        browser: null,
        deviceName: '',
        ipAddress: '127.0.0.1',
        isCurrent: false,
        loginLocation: null,
        loginTime: '2026-01-01T10:00:00Z',
        online: true,
        os: null,
        tokenId: 'tok-unknown-1',
      },
    ];

    const host = await mountOnlineDevices();
    const kickoutButton = host.querySelector(
      '[data-token-id="tok-unknown-1"] button',
    ) as HTMLButtonElement;
    kickoutButton.click();

    await vi.waitFor(() => expect(stubs.reload).toHaveBeenCalledOnce());
    expect(stubs.confirm).toHaveBeenCalledExactlyOnceWith({
      content: 'page.profile.confirmKickout page.profile.unknownDevice',
    });
    expect(stubs.kickoutOnlineDevice).toHaveBeenCalledExactlyOnceWith(
      'tok-unknown-1',
      { __session: signedInSession },
    );
  });
});
