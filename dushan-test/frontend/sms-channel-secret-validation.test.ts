import { createApp, h, nextTick } from 'vue';

import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/sms/channel/data';

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '调试(钉钉)', value: 'DEBUG_DING_TALK' },
      { label: '开启', value: 1 },
    ],
  }),
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountSmsChannelSecretFields() {
  await initComponentAdapter();
  await initSetupVbenForm();
  let api!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: useFormSchema().filter((field) =>
          ['apiSecret', 'id'].includes(field.fieldName),
        ),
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
    () => expect(host.querySelector('input')).not.toBeNull(),
    { timeout: 10_000 },
  );
  return { api, errors, host };
}

it('短信渠道 API 密钥：新增必填并提示中文，编辑留空通过，重置回新增恢复必填', async () => {
  const { api, errors } = await mountSmsChannelSecretFields();

  const createEmpty = await api.validate();
  expect(createEmpty.valid).toBe(false);
  expect(createEmpty.errors?.apiSecret).toBe('请输入短信 API 密钥');

  await api.setValues({ apiSecret: 'secret-value' });
  await nextTick();
  expect((await api.validate()).valid).toBe(true);

  await api.setValues({ apiSecret: '', id: '9007199254740993' });
  await vi.waitFor(async () => {
    expect((await api.validate()).valid).toBe(true);
  });

  await api.reset();
  await vi.waitFor(async () => {
    const resetResult = await api.validate();
    expect(resetResult.valid).toBe(false);
    expect(resetResult.errors?.apiSecret).toBe('请输入短信 API 密钥');
  });

  expect(errors).toEqual([]);
});
