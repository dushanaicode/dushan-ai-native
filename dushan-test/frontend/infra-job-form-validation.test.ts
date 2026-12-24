import { createApp, h, nextTick } from 'vue';

import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm, useVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import { useFormSchema } from '#/views/infra/job/data';
import InfraJobForm from '#/views/infra/job/modules/form.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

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

async function mountJobForm() {
  vi.stubEnv('VITE_DOC_ALERT_ENABLED', 'true');
  vi.stubEnv('VITE_DEEP_DIVE_SITE_URL', '');
  vi.stubEnv('VITE_DOC_SITE_URL', '');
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
        host.querySelector('input[placeholder="请输入任务名称"]'),
      ).not.toBeNull(),
    { timeout: 10_000 },
  );
  return { api };
}

describe('定时任务表单校验与编辑详情失败锁死', () => {
  it('拒绝六段 CRON、超上限重试次数/间隔及非正数监控超时，接受合法边界值', async () => {
    const { api } = await mountJobForm();
    const validBase = {
      cronExpression: '0 2 * * *',
      handlerName: 'infra.job.log.clean',
      monitorTimeout: null,
      name: '日志清理',
      retryCount: 0,
      retryInterval: 0,
    };

    await api.setValues(validBase);
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: true });

    await api.setValues({ ...validBase, cronExpression: '0 0 12 * * ?' });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: false });

    await api.setValues({ ...validBase, retryCount: 101 });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: false });

    await api.setValues({ ...validBase, retryInterval: 86_400_001 });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: false });

    await api.setValues({ ...validBase, monitorTimeout: 0 });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: false });

    await api.setValues({ ...validBase, monitorTimeout: 2_147_483_648 });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: false });

    await api.setValues({
      ...validBase,
      monitorTimeout: 60_000,
      retryCount: 100,
      retryInterval: 86_400_000,
    });
    await nextTick();
    await expect(api.validate()).resolves.toMatchObject({ valid: true });
  });

  it('编辑模式加载详情失败时禁用确认且禁止回退为新建', async () => {
    getJob.mockRejectedValueOnce(new Error('任务详情接口失败'));

    await initComponentAdapter();
    await initSetupVbenForm();
    const [Modal, modal] = useVbenModal({ connectedComponent: InfraJobForm });
    const app = createApp({ render: () => h(Modal) });
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });

    modal.setData({ id: '9001' }).open();
    await vi.waitFor(() => expect(getJob).toHaveBeenCalledWith('9001'), {
      timeout: 5000,
    });
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(true), {
      timeout: 5000,
    });

    await modal.onConfirm();
    expect(createJob).not.toHaveBeenCalled();
    expect(updateJob).not.toHaveBeenCalled();
  });
});
