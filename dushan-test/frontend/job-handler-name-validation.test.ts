import { createApp, h, nextTick } from 'vue';

import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/infra/job/data';
import InfraJobForm from '../../dushan-frontend/apps/web-ele/src/views/infra/job/modules/form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const EXPECTED_START_LOWERCASE_MSG = '须以小写字母开头';
const EXPECTED_ALLOWED_CHARS_MSG = '只能用小写字母、数字和 _ . : -';
const EXPECTED_MAX_LENGTH_MSG = '最长 128 个字符';

const { createJob, getJob, updateJob } = vi.hoisted(() => ({
  createJob: vi.fn(),
  getJob: vi.fn(),
  updateJob: vi.fn(),
}));

vi.mock('#/api/infra/job', () => ({
  createJob,
  getJob,
  updateJob,
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  vi.unstubAllEnvs();
  vi.clearAllMocks();
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountJobForm(docSite = '') {
  vi.stubEnv('VITE_DOC_ALERT_ENABLED', 'true');
  vi.stubEnv('VITE_DEEP_DIVE_SITE_URL', '');
  vi.stubEnv('VITE_DOC_SITE_URL', docSite);
  await initComponentAdapter();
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
        host.querySelector('input[placeholder="请输入处理器名称"]'),
      ).not.toBeNull(),
    { timeout: 10_000 },
  );
  return { api, errors, host };
}

it('只为五个清理处理器显示保留期链接，切换处理器时更新并保留站点子路径', async () => {
  const { api, errors, host } = await mountJobForm(
    'https://docs.example.org/base',
  );
  const link = () => host.querySelector<HTMLAnchorElement>('a');
  expect(link()).toBeNull();
  for (const handlerName of [
    'infra.log.access.clean',
    'infra.log.error.clean',
    'infra.job.log.clean',
    'member.user.retention.clean',
    'system.sms.clean',
  ]) {
    await api.setValues({ handlerName });
    await nextTick();
    const guide = link();
    expect(guide?.textContent).toBe('查看保留期参考');
    expect(guide?.target).toBe('_blank');
    expect(guide?.href).toContain(
      'https://docs.example.org/base/zh-hans/dushan-ai-native/guide/deployment/data-retention?utm_source=dushan-ai-native',
    );
    await api.setValues({ handlerName: `${handlerName}.other` });
    await nextTick();
    expect(link()).toBeNull();
  }
  expect(errors).toEqual([]);
});

it('未配置文档站时清理任务不显示链接', async () => {
  const { api, errors, host } = await mountJobForm();
  await api.setValues({ id: '1', handlerName: 'infra.job.log.clean' });
  await nextTick();
  expect(host.querySelector('a')).toBeNull();
  expect(errors).toEqual([]);
});

it('定时任务表单对非法处理器名称给出中文提示，合规名称通过校验', async () => {
  const { api, errors } = await mountJobForm();

  await api.setValues({
    cronExpression: '* * * * *',
    handlerName: '',
    name: '测试任务',
    retryCount: 0,
    retryInterval: 0,
  });
  await nextTick();
  const emptyResult = await api.validate();
  expect(emptyResult.valid).toBe(false);
  expect(emptyResult.errors?.handlerName).toBe('请输入处理器名称');

  for (const [invalidName, expectedMessage] of [
    ['e2er2pNonExistentHandler_2751', EXPECTED_ALLOWED_CHARS_MSG],
    ['1job', EXPECTED_START_LOWERCASE_MSG],
    ['a'.repeat(129), EXPECTED_MAX_LENGTH_MSG],
    ['infra job', EXPECTED_ALLOWED_CHARS_MSG],
    ['_job', EXPECTED_START_LOWERCASE_MSG],
  ] as const) {
    await api.setValues({ handlerName: invalidName });
    await nextTick();
    const invalidResult = await api.validate();
    expect(invalidResult.valid).toBe(false);
    expect(invalidResult.errors?.handlerName).toBe(expectedMessage);
  }

  for (const validName of [
    'a',
    'infra.job.log.clean',
    'a_b.c:d-0',
    'a'.repeat(128),
  ]) {
    await api.setValues({ handlerName: validName });
    await nextTick();
    const validResult = await api.validate();
    expect(validResult.valid).toBe(true);
  }
  expect(errors).toEqual([]);
});

it('新增定时任务弹窗输入含大写字母的处理器名称时在提交前被拦截，不调用创建接口', async () => {
  createJob.mockResolvedValue('1');

  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: InfraJobForm,
  });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });

  modal.open();
  await vi.dynamicImportSettled();

  const nameInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入任务名称"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });
  const handlerInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入处理器名称"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });

  nameInput.value = '测试任务';
  nameInput.dispatchEvent(new Event('input', { bubbles: true }));
  handlerInput.value = 'e2er2pNonExistentHandler_2751';
  handlerInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  await modal.onConfirm();
  await nextTick();

  await vi.waitFor(() => {
    expect(document.body.textContent).toContain(EXPECTED_ALLOWED_CHARS_MSG);
  });
  expect(createJob).not.toHaveBeenCalled();
});
