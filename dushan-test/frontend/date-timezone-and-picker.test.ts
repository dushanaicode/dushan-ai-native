import type { App, Component } from 'vue';

import { createApp, h, nextTick, ref } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { setupI18n } from '@vben/locales';

import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import NotificationCenter from '../../dushan-frontend/apps/web-ele/src/components/notification-center.vue';
import { NotificationRuntime } from '../../dushan-frontend/apps/web-ele/src/services/notifications/runtime';
import { SessionCoordinator } from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import { useFormSchema as useAnnouncementFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/data';
import {
  formatDate,
  formatDateTime,
  setCurrentTimezone,
} from '../../dushan-frontend/packages/@core/base/shared/src/utils/date';
import { globalShareState } from '../../dushan-frontend/packages/effects/common-ui/src/index';

const currentSession = vi.hoisted(() => vi.fn());
vi.mock('#/services/session/runtime', () => ({ getSession: currentSession }));

const nextSelection = vi.hoisted(() => ({
  value: '2026-12-06 18:53:52' as string | string[],
}));

vi.mock('element-plus/es/components/date-picker/index', async () => {
  const { defineComponent, h } = await import('vue');
  return {
    ElDatePicker: defineComponent({
      props: ['modelValue', 'valueFormat', 'type'],
      emits: ['update:modelValue', 'change'],
      setup(props, { emit }) {
        return () =>
          h('div', { 'data-picker': props.type ?? '' }, [
            h('span', { 'data-model': '' }, JSON.stringify(props.modelValue)),
            h(
              'span',
              { 'data-value-format': '' },
              String(props.valueFormat ?? ''),
            ),
            h(
              'button',
              {
                type: 'button',
                'data-select': '',
                onClick() {
                  const value = nextSelection.value;
                  emit('update:modelValue', value);
                  emit('change', value);
                },
              },
              '选择',
            ),
            h(
              'button',
              {
                type: 'button',
                'data-clear': '',
                onClick: () => emit('update:modelValue', null),
              },
              '清空',
            ),
          ]);
      },
    }),
  };
});

vi.mock(
  '../../dushan-frontend/apps/web-ele/src/components/notification-content.vue',
  () => ({
    default: { props: ['content'], render: () => null },
  }),
);

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  setCurrentTimezone();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountApp(app: App) {
  const host = document.createElement('div');
  document.body.append(host);
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => errors.push(error);
  await setupI18n(app);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await nextTick();
  return { host, errors };
}

describe('时间格式化统一按 UTC 解析并转换到目标时区', () => {
  it('Asia/Shanghai 下无偏移 UTC 与带偏移时间统一显示为东八区本地时间', () => {
    setCurrentTimezone('Asia/Shanghai');
    expect(formatDateTime('2026-12-06T10:53:52')).toBe('2026-12-06 18:53:52');
    expect(formatDateTime('2026-12-06 10:53:52')).toBe('2026-12-06 18:53:52');
    expect(formatDateTime('2026-12-06T10:53:52Z')).toBe('2026-12-06 18:53:52');
    expect(formatDateTime('2026-12-06T18:53:52+08:00')).toBe(
      '2026-12-06 18:53:52',
    );
    expect(formatDateTime('2026-12-06T02:53:52-08:00')).toBe(
      '2026-12-06 18:53:52',
    );
  });

  it('跨日转换在东八区向后跨日、西八区向前跨日', () => {
    setCurrentTimezone('Asia/Shanghai');
    expect(formatDateTime('2026-12-06T18:30:00')).toBe('2026-12-07 02:30:00');
    setCurrentTimezone('America/Los_Angeles');
    expect(formatDateTime('2026-12-06T02:30:00')).toBe('2026-12-05 18:30:00');
  });

  it.each(['UTC', 'Asia/Shanghai', 'America/Los_Angeles'])(
    '纯日期在 %s 时区下不做时区换算',
    (timezone) => {
      setCurrentTimezone(timezone);
      expect(formatDate('2026-12-06')).toBe('2026-12-06');
      expect(formatDate('2026-12-06', 'YYYY/MM/DD')).toBe('2026/12/06');
    },
  );

  it('非法日历日期拒绝自动进位并返回原值', () => {
    setCurrentTimezone('Asia/Shanghai');
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(formatDate('2026-02-30')).toBe('2026-02-30');
    expect(formatDateTime('2026-02-30T10:53:52')).toBe('2026-02-30T10:53:52');
    expect(error).toHaveBeenCalledTimes(2);
  });
});

describe('日期时间选择器双向时区适配与公告表单', () => {
  it('DatePicker 和 RangePicker 展示本地时间、提交 UTC，纯日期不换算', async () => {
    setCurrentTimezone('Asia/Shanghai');
    await initComponentAdapter();
    const { DatePicker, RangePicker } = globalShareState.getComponents() as {
      DatePicker: Component;
      RangePicker: Component;
    };

    const rangeState = ref<unknown>([
      '2026-12-06T00:00:00',
      '2026-12-06T15:59:59',
    ]);
    const onRangeUpdate = vi.fn((value) => {
      rangeState.value = value;
    });
    const onRangeChange = vi.fn();
    const { host: rangeHost, errors: rangeErrors } = await mountApp(
      createApp({
        setup() {
          return () =>
            h(RangePicker, {
              modelValue: rangeState.value,
              'onUpdate:modelValue': onRangeUpdate,
              onChange: onRangeChange,
            });
        },
      }),
    );
    await vi.waitFor(() =>
      expect(rangeHost.querySelector('[data-select]')).not.toBeNull(),
    );
    expect(rangeHost.querySelector('[data-model]')?.textContent).toBe(
      JSON.stringify(['2026-12-06 08:00:00', '2026-12-06 23:59:59']),
    );
    nextSelection.value = ['2026-12-06 00:00:00', '2026-12-06 23:59:59'];
    rangeHost.querySelector<HTMLButtonElement>('[data-select]')!.click();
    await nextTick();
    expect(onRangeUpdate).toHaveBeenCalledExactlyOnceWith([
      '2026-12-05T16:00:00',
      '2026-12-06T15:59:59',
    ]);
    expect(onRangeChange).toHaveBeenCalledExactlyOnceWith([
      '2026-12-05T16:00:00',
      '2026-12-06T15:59:59',
    ]);
    rangeHost.querySelector<HTMLButtonElement>('[data-clear]')!.click();
    await nextTick();
    expect(onRangeUpdate).toHaveBeenLastCalledWith(undefined);
    expect(rangeErrors).toEqual([]);

    const dateState = ref<unknown>('2026-12-06');
    const { host: dateHost, errors: dateErrors } = await mountApp(
      createApp({
        setup() {
          return () =>
            h(DatePicker, {
              type: 'date',
              modelValue: dateState.value,
              valueFormat: 'YYYY-MM-DD',
            });
        },
      }),
    );
    await vi.waitFor(() =>
      expect(dateHost.querySelector('[data-model]')).not.toBeNull(),
    );
    expect(dateHost.querySelector('[data-model]')?.textContent).toBe(
      JSON.stringify('2026-12-06'),
    );
    expect(dateHost.querySelector('[data-value-format]')?.textContent).toBe(
      'YYYY-MM-DD',
    );
    expect(dateErrors).toEqual([]);
  });

  it('公告表单的发布时间和过期时间回填显示本地时间，选择后提交 UTC', async () => {
    setCurrentTimezone('Asia/Shanghai');
    await initComponentAdapter();
    await initSetupVbenForm();
    let api!: ReturnType<typeof useVbenForm>[1];
    const { host, errors } = await mountApp(
      createApp({
        setup() {
          const [Form, formApi] = useVbenForm({
            schema: useAnnouncementFormSchema().filter((item) =>
              ['publishTime', 'expireTime'].includes(item.fieldName),
            ),
            showDefaultActions: false,
          });
          api = formApi;
          return () => h(Form);
        },
      }),
    );
    await vi.waitFor(() =>
      expect(host.querySelectorAll('[data-picker="datetime"]')).toHaveLength(2),
    );
    await api.setValues({
      publishTime: '2026-12-06T10:53:52',
      expireTime: '2026-12-07T18:30:00',
    });
    await nextTick();
    const pickers = host.querySelectorAll('[data-picker="datetime"]');
    expect(pickers[0]?.querySelector('[data-model]')?.textContent).toBe(
      JSON.stringify('2026-12-06 18:53:52'),
    );
    expect(pickers[1]?.querySelector('[data-model]')?.textContent).toBe(
      JSON.stringify('2026-12-08 02:30:00'),
    );

    nextSelection.value = '2026-12-06 18:53:52';
    pickers[0]!.querySelector<HTMLButtonElement>('[data-select]')!.click();
    await nextTick();
    nextSelection.value = '2026-12-08 02:30:00';
    pickers[1]!.querySelector<HTMLButtonElement>('[data-select]')!.click();
    await nextTick();

    expect(await api.getValues()).toMatchObject({
      publishTime: '2026-12-06 10:53:52',
      expireTime: '2026-12-07 18:30:00',
    });
    expect(errors).toEqual([]);
  });
});

describe('顶部通知中心时间按本地时区格式化', () => {
  it.each([
    ['2026-12-06T10:53:52', '2026-12-06 18:53:52'],
    ['2026-12-06T10:53:52+00:00', '2026-12-06 18:53:52'],
  ])('通知列表和详情弹窗统一显示本地时间：%s', async (createTime, expected) => {
    setCurrentTimezone('Asia/Shanghai');
    const session = new SessionCoordinator({
      read: () => ({
        generation: 'notice-time',
        token: 'fixture',
        userId: '1',
      }),
      write: () => {},
      refresh: async () => ({ accessToken: 'fixture', userId: '1' }),
      expire: async () => {},
      lock: (operation) => operation(),
      subscribe: () => () => {},
    });
    currentSession.mockReturnValue(session);
    const notice = {
      id: 'notice-1',
      title: '时区校验通知',
      content: '',
      createTime,
      isRead: false,
    };
    const runtime = new NotificationRuntime({
      session,
      storage: sessionStorage,
      storageKey: 'notice-center-time-test',
      recentLimit: 20,
      pollIntervalMs: 120_000,
      ports: {
        list: async () => ({ items: [notice], total: 1 }),
        unread: async () => 1,
        read: async () => {},
        readAll: async () => {},
        notify: () => {},
        onError: () => {},
      },
    });
    runtime.addNotification(notice);
    cleanups.push(() => {
      runtime.dispose();
      session.dispose();
      sessionStorage.removeItem('notice-center-time-test');
    });
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: { render: () => null } }],
    });
    const app = createApp(NotificationCenter, { runtime });
    app.use(router);
    await router.push('/');
    const { host, errors } = await mountApp(app);
    host.querySelector<HTMLButtonElement>('button[aria-label]')?.click();
    await vi.waitFor(() =>
      expect(
        [...document.querySelectorAll('.el-popover time')].map((item) =>
          item.textContent?.trim(),
        ),
      ).toEqual([expected]),
    );
    const button = [
      ...document.querySelectorAll<HTMLButtonElement>('.el-popover button'),
    ].find((item) => item.textContent?.includes(notice.title));
    expect(button).toBeDefined();
    button?.click();
    await vi.waitFor(() =>
      expect(
        document.querySelector('[role="dialog"] time')?.textContent?.trim(),
      ).toBe(expected),
    );
    expect(errors).toEqual([]);
  });
});
