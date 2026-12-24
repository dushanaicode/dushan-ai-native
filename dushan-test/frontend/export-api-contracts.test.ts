import { createApp, h, nextTick } from 'vue';

import {
  assert,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { setupI18n } from '#/locales';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { exportApiAccessLog } from '../../dushan-frontend/apps/web-ele/src/api/infra/api-access-log/index';
import { exportApiErrorLog } from '../../dushan-frontend/apps/web-ele/src/api/infra/api-error-log/index';
import { exportConfigData } from '../../dushan-frontend/apps/web-ele/src/api/infra/config/data/index';
import { getSimpleConfigTypeList } from '../../dushan-frontend/apps/web-ele/src/api/infra/config/type';
import { exportConfigType } from '../../dushan-frontend/apps/web-ele/src/api/infra/config/type/index';
import { exportDataSourceConfig } from '../../dushan-frontend/apps/web-ele/src/api/infra/data-source-config/index';
import { exportJob } from '../../dushan-frontend/apps/web-ele/src/api/infra/job/index';
import { exportJobLog } from '../../dushan-frontend/apps/web-ele/src/api/infra/job/log/index';
import { exportMq } from '../../dushan-frontend/apps/web-ele/src/api/infra/mq/index';
import { exportMqLog } from '../../dushan-frontend/apps/web-ele/src/api/infra/mq/log/index';
import { exportDictData } from '../../dushan-frontend/apps/web-ele/src/api/system/dict/data/index';
import { getSimpleDictTypeList } from '../../dushan-frontend/apps/web-ele/src/api/system/dict/type';
import { exportDictType } from '../../dushan-frontend/apps/web-ele/src/api/system/dict/type/index';
import { exportLoginLog } from '../../dushan-frontend/apps/web-ele/src/api/system/logger/loginlog/index';
import { exportOperateLog } from '../../dushan-frontend/apps/web-ele/src/api/system/logger/operatelog/index';
import { exportMailAccount } from '../../dushan-frontend/apps/web-ele/src/api/system/mail/account/index';
import { exportMailLog } from '../../dushan-frontend/apps/web-ele/src/api/system/mail/log/index';
import { exportMailTemplate } from '../../dushan-frontend/apps/web-ele/src/api/system/mail/template/index';
import { exportPost } from '../../dushan-frontend/apps/web-ele/src/api/system/post/index';
import { exportRole } from '../../dushan-frontend/apps/web-ele/src/api/system/role/index';
import { exportSmsLog } from '../../dushan-frontend/apps/web-ele/src/api/system/sms/log/index';
import { exportSmsTemplate } from '../../dushan-frontend/apps/web-ele/src/api/system/sms/template/index';
import { exportUser } from '../../dushan-frontend/apps/web-ele/src/api/system/user/index';
import { ExportTask } from '../../dushan-frontend/apps/web-ele/src/components/export-table/task';
import JobForm from '../../dushan-frontend/apps/web-ele/src/views/infra/job/modules/form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src/index';
import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const client = vi.hoisted(() => ({
  download: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: client }));

beforeEach(() => {
  vi.clearAllMocks();
});

describe('导出 API 查询契约', () => {
  it.each([
    ['/infra/logger/api-access-log/export-excel', exportApiAccessLog],
    ['/infra/logger/api-error-log/export-excel', exportApiErrorLog],
    ['/infra/config/export-excel', exportConfigData],
    ['/infra/config/type/export-excel', exportConfigType],
    ['/infra/data-source/export-excel', exportDataSourceConfig],
    ['/infra/job/export-excel', exportJob],
    ['/infra/job/log/export-excel', exportJobLog],
    ['/infra/mq/export-excel', exportMq],
    ['/infra/mq/log/export-excel', exportMqLog],
    ['/system/dict/data/export-excel', exportDictData],
    ['/system/dict/type/export-excel', exportDictType],
    ['/system/logger/login-log/export-excel', exportLoginLog],
    ['/system/logger/operate-log/export-excel', exportOperateLog],
    ['/system/mail/account/export-excel', exportMailAccount],
    ['/system/mail/log/export-excel', exportMailLog],
    ['/system/mail/template/export-excel', exportMailTemplate],
    ['/system/dept/post/export-excel', exportPost],
    ['/system/permission/role/export-excel', exportRole],
    ['/system/sms/log/export-excel', exportSmsLog],
    ['/system/sms/template/export-excel', exportSmsTemplate],
    ['/system/user/export-excel', exportUser],
  ])('%s 使用重复键传递导出字段', async (url, exportApi) => {
    const params = { fields: ['id', 'create_time'] };
    const file = new Blob(['excel']);
    client.download.mockResolvedValueOnce(file);

    expect(await exportApi(params)).toBe(file);
    expect(client.download).toHaveBeenCalledExactlyOnceWith(url, {
      params,
      paramsSerializer: 'repeat',
    });
  });

  it('字典和配置类型精简列表使用统一路径，配置模块筛选保留，非数组响应立即报错', async () => {
    client.get.mockResolvedValueOnce([]).mockResolvedValueOnce([]);
    await getSimpleDictTypeList();
    await getSimpleConfigTypeList('system');

    expect(client.get.mock.calls).toEqual([
      ['/system/dict/type/simple-list'],
      ['/infra/config/type/simple-list', { params: { module: 'system' } }],
    ]);

    client.get
      .mockResolvedValueOnce({ list: [] })
      .mockResolvedValueOnce({ items: [], total: 0 });
    await expect(getSimpleDictTypeList()).rejects.toThrow(/列表响应/);
    await expect(getSimpleConfigTypeList('system')).rejects.toThrow(/列表响应/);
  });

  it.each([
    ['/infra/logger/api-access-log/export-excel', exportApiAccessLog],
    ['/infra/logger/api-error-log/export-excel', exportApiErrorLog],
    ['/infra/config/export-excel', exportConfigData],
    ['/infra/config/type/export-excel', exportConfigType],
    ['/infra/data-source/export-excel', exportDataSourceConfig],
    ['/infra/job/export-excel', exportJob],
    ['/infra/job/log/export-excel', exportJobLog],
    ['/infra/mq/export-excel', exportMq],
    ['/infra/mq/log/export-excel', exportMqLog],
    ['/system/dict/data/export-excel', exportDictData],
    ['/system/dict/type/export-excel', exportDictType],
    ['/system/logger/login-log/export-excel', exportLoginLog],
    ['/system/logger/operate-log/export-excel', exportOperateLog],
    ['/system/mail/account/export-excel', exportMailAccount],
    ['/system/mail/log/export-excel', exportMailLog],
    ['/system/mail/template/export-excel', exportMailTemplate],
    ['/system/dept/post/export-excel', exportPost],
    ['/system/permission/role/export-excel', exportRole],
    ['/system/sms/log/export-excel', exportSmsLog],
    ['/system/sms/template/export-excel', exportSmsTemplate],
    ['/system/user/export-excel', exportUser],
  ])('%s 透传取消信号 signal 到下载请求', async (url, exportApi) => {
    const params = { fields: ['id', 'create_time'] };
    const controller = new AbortController();
    const file = new Blob(['excel']);
    client.download.mockResolvedValueOnce(file);

    expect(await exportApi(params, controller.signal)).toBe(file);
    expect(client.download).toHaveBeenCalledExactlyOnceWith(url, {
      params,
      paramsSerializer: 'repeat',
      signal: controller.signal,
    });
  });

  it.each([
    ['/system/dict/data/export-excel', exportDictData],
    ['/infra/config/export-excel', exportConfigData],
  ])(
    '取消导出任务时 %s 下载请求携带 signal 并被中止',
    async (url, exportApi) => {
      const pending = Promise.withResolvers<Blob>();
      let receivedSignal: AbortSignal | undefined;
      client.download.mockImplementationOnce(
        (_url: string, config?: { signal?: AbortSignal }) => {
          receivedSignal = config?.signal;
          return pending.promise;
        },
      );

      const save = vi.fn();
      const task = new ExportTask(save);
      const running = task.run(
        {
          columns: [{ field: 'id', title: '编号' }],
          exportApi,
          fileName: 'export.xlsx',
          searchParams: {},
        },
        ['id'],
      );

      expect(client.download).toHaveBeenCalledExactlyOnceWith(
        url,
        expect.objectContaining({
          params: { fields: ['id'] },
          paramsSerializer: 'repeat',
          signal: expect.any(AbortSignal),
        }),
      );
      expect(receivedSignal?.aborted).toBe(false);

      task.cancel();
      expect(receivedSignal?.aborted).toBe(true);
      pending.resolve(new Blob(['late']));
      await expect(running).rejects.toMatchObject({ name: 'AbortError' });
      expect(save).not.toHaveBeenCalled();
    },
  );
});

it('定时任务表单新增和编辑只提交保存字段，保留零重试值', async () => {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: JobForm });
  const onSuccess = vi.fn();
  const app = createApp(() => h(Modal, { onSuccess }));
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.open();
  await vi.dynamicImportSettled();
  function nameInput() {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入任务名称"]',
    );
    assert(input);
    return input;
  }
  const name = await vi.waitFor(nameInput);
  const handler = document.querySelector<HTMLInputElement>(
    'input[placeholder="请输入处理器名称"]',
  );
  assert(handler);
  name.value = '日志清理';
  name.dispatchEvent(new Event('input', { bubbles: true }));
  handler.value = 'infra.job.clean';
  handler.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();
  modal.onConfirm();
  await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
  const values = {
    cronExpression: '* * * * *',
    handlerName: 'infra.job.clean',
    handlerParam: undefined,
    id: undefined,
    monitorTimeout: undefined,
    name: '日志清理',
    retryCount: 0,
    retryInterval: 0,
  };
  expect(client.post.mock.calls).toStrictEqual([
    ['/infra/job/create', values, { __session: signedInSession }],
  ]);

  const edit = {
    ...values,
    id: '8001',
    handlerParam: 'daily',
    monitorTimeout: 5000,
    name: '每日清理',
  };
  client.get.mockResolvedValueOnce({
    ...edit,
    status: 1,
    createTime: '2026-12-06T10:53:52',
  });
  modal.setData({ id: edit.id }).open();
  await vi.waitFor(() => expect(nameInput().value).toBe(edit.name));
  expect(client.get).toHaveBeenCalledExactlyOnceWith('/infra/job/get?id=8001');
  const editedName = nameInput();
  editedName.value = '历史日志清理';
  editedName.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();
  modal.onConfirm();
  await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(2));
  expect(client.put.mock.calls).toStrictEqual([
    [
      '/infra/job/update',
      { ...edit, name: '历史日志清理' },
      { __session: signedInSession },
    ],
  ]);
  expect(client.post).toHaveBeenCalledOnce();
});
