import { createApp, h, nextTick } from 'vue';

import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/data';
import { globalShareState } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '通知', value: 1 },
      { label: '草稿', value: 0 },
    ],
  }),
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountAnnouncementForm() {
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
  category: 1,
  content: '<p>公告正文</p>',
  isTop: false,
  publisher: '管理员',
  sort: 0,
  status: 0,
  title: '系统维护公告',
};

it('公告表单发布人留空时前端拦截校验，填写后通过', async () => {
  const { api, errors } = await mountAnnouncementForm();
  await api.setValues({
    ...baseValues,
    publisher: '',
  });
  await nextTick();

  const missingResult = await api.validate();
  expect(missingResult.valid).toBe(false);
  expect(missingResult.errors?.publisher).toBeTruthy();

  await api.setValues({ publisher: '管理员' });
  await nextTick();
  const validResult = await api.validate();
  expect(validResult.valid).toBe(true);
  expect(errors).toEqual([]);
});

it('公告表单过期时间早于或等于发布时间时拦截并提示，晚于或留空时放行', async () => {
  const { api, errors } = await mountAnnouncementForm();

  await api.setValues({
    ...baseValues,
    publishTime: '2026-12-08 10:00:00',
    expireTime: '2026-12-06 10:00:00',
  });
  await vi.waitFor(
    async () => {
      const invalid = await api.validate();
      expect(invalid.valid).toBe(false);
      expect(invalid.errors?.expireTime).toBe('过期时间必须晚于发布时间');
    },
    { timeout: 5000 },
  );

  await api.setValues({
    publishTime: '2026-12-08T10:00:00',
    expireTime: '2026-12-08 09:59:59',
  });
  await vi.waitFor(
    async () => {
      const invalidMixed = await api.validate();
      expect(invalidMixed.valid).toBe(false);
      expect(invalidMixed.errors?.expireTime).toBe('过期时间必须晚于发布时间');
    },
    { timeout: 5000 },
  );

  await api.setValues({
    publishTime: '2026-12-08T10:00:00',
    expireTime: '2026-12-08 10:00:00',
  });
  await vi.waitFor(
    async () => {
      const equalResult = await api.validate();
      expect(equalResult.valid).toBe(false);
      expect(equalResult.errors?.expireTime).toBe('过期时间必须晚于发布时间');
    },
    { timeout: 5000 },
  );

  await api.setValues({
    publishTime: '2026-12-08 10:00:00',
    expireTime: '2026-12-09 10:00:00',
  });
  await vi.waitFor(async () => {
    expect((await api.validate()).valid).toBe(true);
  });

  await api.setValues({
    publishTime: null,
    expireTime: null,
  });
  await vi.waitFor(async () => {
    expect((await api.validate()).valid).toBe(true);
  });
  expect(errors).toEqual([]);
});
