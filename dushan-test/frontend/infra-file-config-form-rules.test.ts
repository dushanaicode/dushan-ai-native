import { createApp, h, nextTick } from 'vue';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm, useVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import { useFormSchema } from '#/views/infra/fileConfig/data';

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) => {
      if (type === 'infra_boolean_string') {
        return [
          { label: '是', value: true },
          { label: '否', value: false },
        ];
      }
      return [
        { label: 'FTP', value: 11 },
        { label: 'SFTP', value: 12 },
        { label: 'S3', value: 20 },
      ];
    },
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountFileConfigForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  let form!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, api] = useVbenForm({
        schema: useFormSchema(),
        showDefaultActions: false,
      });
      form = api;
      return () => h(Form);
    },
  });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { form, host };
}

it('S3 存储配置编辑回填 domain 为 null 时校验放行', async () => {
  const { form } = await mountFileConfigForm();
  await form.setValues({
    id: '10300000040005',
    name: 'S3 生产桶',
    storage: 20,
    config: {
      endpoint: 'https://s3.example.test',
      bucket: 'prod-bucket',
      region: 'cn-east-1',
      enablePathStyleAccess: false,
      domain: null,
    },
    remark: '无自定义域名',
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);
});

it('SFTP 存储配置要求 knownHosts 必填', async () => {
  const { form } = await mountFileConfigForm();
  const baseValues = {
    name: 'SFTP 存储',
    storage: 12,
    config: {
      basePath: '/data',
      domain: 'https://files.example.test',
      host: '127.0.0.1',
      port: 22,
      username: 'sftp-user',
      password: 'sftp-password',
      knownHosts: '',
    },
  };
  await form.setValues(baseValues);
  await vi.waitFor(async () => {
    expect((await form.validate()).valid).toBe(false);
  });

  await form.setValues({
    ...baseValues,
    config: {
      ...baseValues.config,
      knownHosts: '/etc/ssh/known_hosts',
    },
  });
  await vi.waitFor(async () => {
    expect((await form.validate()).valid).toBe(true);
  });
});

it('FTP 连接模式仅保留 PASV，端口限定 1 到 65535', async () => {
  const schema = useFormSchema();
  const modeField = schema.find((item) => item.fieldName === 'config.mode');
  const modeOptions = (
    modeField?.componentProps as { options?: Array<{ value: string }> }
  )?.options;
  expect(modeOptions?.map((item) => item.value)).toEqual(['PASV']);

  const portField = schema.find((item) => item.fieldName === 'config.port');
  const portProps = portField?.componentProps as { max?: number; min?: number };
  expect(portProps?.min).toBe(1);
  expect(portProps?.max).toBe(65_535);

  const { form } = await mountFileConfigForm();
  const ftpBase = {
    name: 'FTP 存储',
    storage: 11,
    config: {
      basePath: '/data',
      domain: 'https://files.example.test',
      host: '127.0.0.1',
      username: 'ftp-user',
      password: 'ftp-password',
      mode: 'PASV',
    },
  };

  await form.setValues({
    ...ftpBase,
    config: { ...ftpBase.config, port: 0 },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...ftpBase,
    config: { ...ftpBase.config, port: 65_536 },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...ftpBase,
    config: { ...ftpBase.config, port: 21 },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);
});
