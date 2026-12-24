import { createApp, h, nextTick } from 'vue';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/infra/fileConfig/data';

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

async function mountSchemaForm() {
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
  const container = document.createElement('div');
  document.body.append(container);
  app.mount(container);
  onTestFinished(() => {
    app.unmount();
    container.remove();
  });
  return form;
}

it('编辑和新建 S3 配置必填 Region，变更接收端或主密钥须重填凭据', async () => {
  const form = await mountSchemaForm();
  const baseConfig = {
    endpoint: 'http://127.0.0.1:9000',
    bucket: 'origin-bucket',
    region: 'us-east-1',
    enablePathStyleAccess: false,
    domain: '',
  };
  const editValues = {
    id: '10300000040005',
    name: 'MinIO',
    storage: 20,
    config: baseConfig,
  };

  // 1) 编辑态未变更接收端且具备 Region 时，留空凭据校验通过
  await form.setValues(editValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  // 2) 编辑态清空或纯空白 Region 时校验不通过
  for (const invalidRegion of ['', '   ']) {
    await form.setValues({
      ...editValues,
      config: { ...baseConfig, region: invalidRegion },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(false);
  }

  // 3) 编辑态变更 bucket / endpoint / region / enablePathStyleAccess 时必须重填凭据
  for (const patch of [
    { bucket: 'new-bucket' },
    { endpoint: 'https://s3.other.example.test' },
    { region: 'ap-southeast-1' },
    { enablePathStyleAccess: true },
  ]) {
    await form.setValues({
      ...editValues,
      config: { ...baseConfig, ...patch, accessKey: '', accessSecret: '' },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(false);

    await form.setValues({
      ...editValues,
      config: {
        ...baseConfig,
        ...patch,
        accessKey: 'new-key',
        accessSecret: 'new-secret',
      },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(true);
  }

  // 3.5) 规范化后等价端点（协议大小写/尾斜杠）恢复原接收端时，留空凭据重新放行
  await form.setValues({
    ...editValues,
    config: {
      ...baseConfig,
      endpoint: 'HTTP://127.0.0.1:9000/',
      accessKey: '',
      accessSecret: '',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  // 4) 编辑态未改接收端但填写了新 accessKey 时必须同时填写 accessSecret
  await form.setValues({
    ...editValues,
    config: { ...baseConfig, accessKey: 'rotated-key', accessSecret: '' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...editValues,
    config: {
      ...baseConfig,
      accessKey: 'rotated-key',
      accessSecret: 'rotated-secret',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  // 5) 新建配置必须填写 Region 与凭据
  await form.setValues({
    id: undefined,
    name: 'New MinIO',
    storage: 20,
    config: {
      endpoint: 'http://127.0.0.1:9000',
      bucket: 'new-bucket',
      region: '',
      enablePathStyleAccess: false,
      accessKey: 'fixture-key',
      accessSecret: 'fixture-secret',
      domain: '',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    id: undefined,
    name: 'New MinIO',
    storage: 20,
    config: {
      endpoint: 'http://127.0.0.1:9000',
      bucket: 'new-bucket',
      region: 'us-east-1',
      enablePathStyleAccess: false,
      accessKey: '',
      accessSecret: '',
      domain: '',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    id: undefined,
    name: 'New MinIO',
    storage: 20,
    config: {
      endpoint: 'http://127.0.0.1:9000',
      bucket: 'new-bucket',
      region: 'us-east-1',
      enablePathStyleAccess: false,
      accessKey: 'fixture-key',
      accessSecret: 'fixture-secret',
      domain: '',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);
});

it('编辑 SFTP 未改目标与信任配置可留空密码，变更主机/端口/账号或 knownHosts 须重填密码', async () => {
  const form = await mountSchemaForm();
  const baseConfig = {
    basePath: '/files',
    domain: 'https://files.example.test',
    host: 'sftp.example.test',
    port: 22,
    username: 'sftp-user',
    knownHosts: 'sftp.example.test ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI000',
  };
  const editValues = {
    id: '10300000040006',
    name: 'SFTP',
    storage: 12,
    config: baseConfig,
  };

  await form.setValues(editValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  for (const patch of [
    { host: 'other.example.test' },
    { port: 2222 },
    { username: 'other-user' },
    {
      knownHosts: 'sftp.example.test ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI111',
    },
  ]) {
    await form.setValues({
      ...editValues,
      config: { ...baseConfig, ...patch, password: '' },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(false);

    await form.setValues({
      ...editValues,
      config: { ...baseConfig, ...patch, password: 'new-password' },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(true);
  }
});

it('编辑 FTP 未改目标与账号可留空密码，变更主机/端口或用户名须重填密码', async () => {
  const form = await mountSchemaForm();
  const baseConfig = {
    basePath: '/files',
    domain: 'https://files.example.test',
    host: 'ftp.example.test',
    port: 21,
    username: 'ftp-user',
    mode: 'PASV',
  };
  const editValues = {
    id: '10300000040007',
    name: 'FTP',
    storage: 11,
    config: baseConfig,
  };

  await form.setValues(editValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  for (const patch of [
    { host: 'other-ftp.example.test' },
    { port: 2121 },
    { username: 'other-user' },
  ]) {
    await form.setValues({
      ...editValues,
      config: { ...baseConfig, ...patch, password: '' },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(false);

    await form.setValues({
      ...editValues,
      config: { ...baseConfig, ...patch, password: 'new-password' },
    });
    await nextTick();
    expect((await form.validate()).valid).toBe(true);
  }
});

it('重置表单或切回新建后再编辑同一配置时按最新服务端配置重设基准', async () => {
  const form = await mountSchemaForm();
  const s3Base = {
    endpoint: 'http://127.0.0.1:9000',
    bucket: 'origin-bucket',
    region: 'us-east-1',
    enablePathStyleAccess: false,
    domain: '',
  };
  const s3EditValues = {
    id: '10300000040008',
    name: 'MinIO',
    storage: 20,
    config: s3Base,
  };

  await form.setValues(s3EditValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  // 1) 关闭弹窗调用 resetForm() 后再打开同一 ID，服务端 bucket 已更新为 updated-bucket
  await form.resetForm();
  await nextTick();
  await form.setValues({
    ...s3EditValues,
    config: { ...s3Base, bucket: 'updated-bucket' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  // 改回旧值 origin-bucket 且不填凭据必须拦截
  await form.setValues({
    ...s3EditValues,
    config: {
      ...s3Base,
      bucket: 'origin-bucket',
      accessKey: '',
      accessSecret: '',
    },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  // 2) 编辑 SFTP → 切新建态（id 置空）→ 再编辑同一 ID，按最新 host 重设基准
  const sftpBase = {
    basePath: '/files',
    domain: 'https://files.example.test',
    host: 'sftp-origin.example.test',
    port: 22,
    username: 'sftp-user',
    knownHosts:
      'sftp-origin.example.test ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI000',
  };
  const sftpEditValues = {
    id: '10300000040009',
    name: 'SFTP',
    storage: 12,
    config: sftpBase,
  };

  await form.setValues(sftpEditValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  await form.setValues({
    id: undefined,
    name: 'New SFTP',
    storage: 12,
    config: { ...sftpBase, password: 'new-password' },
  });
  await nextTick();

  await form.setValues({
    ...sftpEditValues,
    config: { ...sftpBase, host: 'sftp-updated.example.test', password: '' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  await form.setValues({
    ...sftpEditValues,
    config: { ...sftpBase, host: 'sftp-origin.example.test', password: '' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);
});

it('编辑 S3 未变更接收端时纯空白凭据被校验拒绝', async () => {
  const form = await mountSchemaForm();
  const baseConfig = {
    endpoint: 'http://127.0.0.1:9000',
    bucket: 'origin-bucket',
    region: 'us-east-1',
    enablePathStyleAccess: false,
    domain: '',
  };
  const editValues = {
    id: '10300000040010',
    name: 'MinIO',
    storage: 20,
    config: baseConfig,
  };

  await form.setValues(editValues);
  await nextTick();
  expect((await form.validate()).valid).toBe(true);

  await form.setValues({
    ...editValues,
    config: { ...baseConfig, accessKey: '   ', accessSecret: '' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...editValues,
    config: { ...baseConfig, accessKey: '   ', accessSecret: 'valid-secret' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...editValues,
    config: { ...baseConfig, accessKey: '', accessSecret: '   ' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(false);

  await form.setValues({
    ...editValues,
    config: { ...baseConfig, accessKey: '', accessSecret: '' },
  });
  await nextTick();
  expect((await form.validate()).valid).toBe(true);
});
