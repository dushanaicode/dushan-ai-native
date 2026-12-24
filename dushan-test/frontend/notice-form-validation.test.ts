import { createApp, h, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/data';
import { globalShareState } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/api/system/dept', () => ({
  getSimpleDeptList: vi.fn(async () => []),
}));
vi.mock('#/api/system/mail/account', () => ({
  getSimpleMailAccountList: vi.fn(async () => []),
}));
vi.mock('#/api/system/sms/template', () => ({
  getSimpleSmsTemplateList: vi.fn(async () => []),
}));
vi.mock('#/services/user-select/ports', () => ({
  createUserSelectPorts: () => ({}),
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) => {
      if (type === 'system_notification_channel') {
        return [{ label: '站内信', value: 'INTERNAL' }];
      }
      return [{ label: '默认', value: 1 }];
    },
  }),
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountNoticeForm() {
  await initComponentAdapter();
  globalShareState.setComponents({
    ...globalShareState.getComponents(),
    RichTextarea: {
      props: ['modelValue'],
      render(this: { modelValue?: string }) {
        return h('textarea', { value: this.modelValue ?? '' });
      },
    },
  });
  await initSetupVbenForm();
  let api!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: useFormSchema(),
        showDefaultActions: false,
      });
      api = formApi;
      return () => h(Form);
    },
  });
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => errors.push(error);
  app.use(createPinia());
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  await vi.waitFor(
    () =>
      expect(
        host.querySelector('input[placeholder="请输入发布人"]'),
      ).not.toBeNull(),
    { timeout: 10_000 },
  );
  return { api, errors, host };
}

const baseValues = {
  channels: ['INTERNAL'],
  content: '<p>通知正文</p>',
  publisher: '渡山管理员',
  status: 1,
  title: '系统升级通知',
  type: 1,
  userType: 1,
};

it('通知表单发布人留空时前端拦截并提示“请输入发布人”，填写后通过', async () => {
  const { api, errors } = await mountNoticeForm();

  const initialResult = await api.validate();
  expect(initialResult.valid).toBe(false);
  expect(initialResult.errors?.publisher).toBe('请输入发布人');

  await api.setValues({
    ...baseValues,
    publisher: '',
  });
  await nextTick();

  const emptyResult = await api.validate();
  expect(emptyResult.valid).toBe(false);
  expect(emptyResult.errors?.publisher).toBe('请输入发布人');

  await api.setValues({ publisher: '渡山管理员' });
  await nextTick();
  const validResult = await api.validate();
  expect(validResult.valid).toBe(true);
  expect(errors).toEqual([]);
});

it('通知表单推送渠道未选、空值或清空时提示“请选择推送渠道”，选中后通过', async () => {
  const { api, errors } = await mountNoticeForm();

  const initialResult = await api.validate();
  expect(initialResult.valid).toBe(false);
  expect(initialResult.errors?.channels).toBe('请选择推送渠道');

  for (const emptyChannels of [undefined, null, []]) {
    await api.setValues({
      ...baseValues,
      channels: emptyChannels,
    });
    await nextTick();

    const emptyResult = await api.validate();
    expect(emptyResult.valid).toBe(false);
    expect(emptyResult.errors?.channels).toBe('请选择推送渠道');
  }

  await api.setValues({ channels: ['INTERNAL'] });
  await nextTick();
  const validResult = await api.validate();
  expect(validResult.valid).toBe(true);
  expect(errors).toEqual([]);
});
