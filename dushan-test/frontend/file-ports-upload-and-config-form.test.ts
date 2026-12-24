import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeAll, beforeEach, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import CropperAvatar from '../../dushan-frontend/apps/web-ele/src/components/cropper-avatar.vue';
import { uploadCroppedAvatar } from '../../dushan-frontend/apps/web-ele/src/components/upload/avatar';
import FileUpload from '../../dushan-frontend/apps/web-ele/src/components/upload/file-upload.vue';
import { UploadQueue } from '../../dushan-frontend/apps/web-ele/src/components/upload/files';
import { createFilePorts } from '../../dushan-frontend/apps/web-ele/src/services/file/ports';
import { normalizeFileConfigValues } from '../../dushan-frontend/apps/web-ele/src/views/infra/fileConfig/data';
import InfraFileConfigForm from '../../dushan-frontend/apps/web-ele/src/views/infra/fileConfig/modules/form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: mocks.capture }),
}));

const mocks = vi.hoisted(() => ({
  capture: vi.fn(),
  createFileConfig: vi.fn(),
  getFileConfig: vi.fn(),
  messageError: vi.fn(),
  messageSuccess: vi.fn(),
  updateFileConfig: vi.fn(),
  uploadBusinessFile: vi.fn(),
}));

vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>();
  return {
    ...actual,
    ElMessage: {
      error: mocks.messageError,
      success: mocks.messageSuccess,
    },
  };
});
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
        { label: '数据库', value: 1 },
        { label: '本地', value: 10 },
        { label: 'S3', value: 20 },
      ];
    },
  }),
}));
vi.mock('#/api/infra/file', () => ({
  uploadBusinessFile: mocks.uploadBusinessFile,
}));
vi.mock('#/api/infra/file-config', () => ({
  createFileConfig: mocks.createFileConfig,
  getFileConfig: mocks.getFileConfig,
  updateFileConfig: mocks.updateFileConfig,
}));

beforeAll(() => setupI18n(createApp(() => null)));

beforeEach(() => {
  vi.resetAllMocks();
  mocks.capture.mockReturnValue({
    generation: 'first',
    token: 'old',
    userId: '1',
  });
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('裁剪中同人重登，裁剪结束后不再发送原头像', async () => {
  mocks.uploadBusinessFile.mockResolvedValueOnce('avatar.png');
  const crop = Promise.withResolvers<Blob>();
  const ports = createFilePorts('avatar');
  const result = uploadCroppedAvatar({
    cropper: { getCropImage: () => crop.promise },
    maxSize: 2,
    ports,
    signal: new AbortController().signal,
  });
  mocks.capture.mockReturnValue({
    generation: 'second',
    token: 'next',
    userId: '1',
  });
  crop.resolve(new Blob(['png'], { type: 'image/png' }));
  await expect(result).rejects.toThrow('登录会话已经变化');
  expect(mocks.uploadBusinessFile).not.toHaveBeenCalled();
});

it('排队上传在首项响应前换人，既不回填也不继续上传', async () => {
  const ports = createFilePorts('form-file');
  const write = vi.fn();
  const queue = new UploadQueue({
    limits: () => ({ accept: '', maxNumber: 2, maxSize: 1 }),
    ports: () => ports,
    write,
  });
  const first = Promise.withResolvers<string>();
  mocks.uploadBusinessFile
    .mockReturnValueOnce(first.promise)
    .mockResolvedValue('second');
  const pending = queue.add([
    new File(['a'], 'a.txt'),
    new File(['b'], 'b.txt'),
  ]);
  expect(mocks.uploadBusinessFile).toHaveBeenCalledOnce();
  mocks.capture.mockReturnValue({
    generation: 'second',
    token: 'next',
    userId: '2',
  });
  first.resolve('first');
  await expect(pending).rejects.toThrow('登录会话已经变化');
  expect(mocks.uploadBusinessFile).toHaveBeenCalledOnce();
  expect(write).not.toHaveBeenCalled();
  expect(queue.jobs).toEqual([]);
});

it('文件端口解析无效地址或缺失文件名时直接抛出 TypeError，不再伪造成功文件名', async () => {
  const ports = createFilePorts('public-image');
  const signal = new AbortController().signal;

  await expect(ports.resolve(['http://[::1'], signal)).rejects.toThrow(
    TypeError,
  );
  await expect(
    ports.resolve(['https://files.example.test/'], signal),
  ).rejects.toThrow(TypeError);
  await expect(ports.resolve(['javascript:alert(1)'], signal)).rejects.toThrow(
    TypeError,
  );

  mocks.uploadBusinessFile.mockResolvedValueOnce(
    'https://files.example.test/a.png',
  );
  const emptyNameFile = new File(['x'], '', { type: '' });
  await expect(
    ports.upload(emptyNameFile, { onProgress: () => undefined, signal }),
  ).rejects.toThrow(TypeError);
}, 15_000);

it('文件上传与头像裁剪组件在输入节点缺失时点击选择直接提示未就绪', async () => {
  const dummyPorts = {
    resolve: vi.fn(async () => []),
    upload: vi.fn(),
  };

  for (const [Component, buttonSelector] of [
    [FileUpload, 'button'],
    [CropperAvatar, 'button'],
  ] as const) {
    const errors: unknown[] = [];
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp({
      render: () =>
        h(Component, {
          onError: (err: unknown) => errors.push(err),
          ports: dummyPorts,
        }),
    });
    await setupI18n(app);
    try {
      app.mount(host);
      await nextTick();
      const inputEl = host.querySelector('input[type="file"]');
      expect(inputEl).not.toBeNull();
      // 模拟模板输入节点未挂载/已被移除的异常状态
      const vm = (app._instance?.subTree.component?.setupState ?? {}) as Record<
        string,
        unknown
      >;
      const inputRef = (app._instance?.subTree.component?.refs ?? {}) as Record<
        string,
        unknown
      >;
      inputRef.input = null;
      if ('input' in vm && vm.input && typeof vm.input === 'object') {
        (vm.input as { value: unknown }).value = null;
      }
      const btn = host.querySelector(buttonSelector) as HTMLButtonElement;
      btn.click();
      await nextTick();
      expect(errors.length).toBeGreaterThan(0);
      expect(host.textContent).toContain('上传控件未就绪');
    } finally {
      app.unmount();
      host.remove();
    }
  }
}, 15_000);

it('文件配置表单固定打开模式：编辑详情失败禁止退回新增，缺编号直接拦截', async () => {
  await initComponentAdapter();
  await initSetupVbenForm();

  const [Modal, modal] = useVbenModal({
    connectedComponent: InfraFileConfigForm,
  });
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  try {
    app.mount(host);
    await nextTick();

    // 1) 编辑模式但详情加载失败：标题必须是编辑，禁止提交且不能退回新增
    mocks.getFileConfig.mockRejectedValueOnce(new Error('network error'));
    modal.setData({ id: '1001', name: '旧配置' }).open();
    await vi.waitFor(
      () => {
        expect(mocks.getFileConfig).toHaveBeenCalledTimes(1);
      },
      { timeout: 3000 },
    );
    await nextTick();
    expect(modal.store.state.confirmDisabled).toBe(true);
    expect(document.body.textContent).toContain('修改文件配置');
    expect(document.body.textContent).toContain('加载文件配置详情失败');

    await modal.onConfirm?.();
    expect(mocks.createFileConfig).not.toHaveBeenCalled();
    expect(mocks.updateFileConfig).not.toHaveBeenCalled();

    // 2) 关闭后再以缺失 id 的对象打开编辑：明确报错、禁止确认且不调用创建
    modal.close();
    await nextTick();
    modal.setData({ name: '缺ID配置' }).open();
    await vi.waitFor(
      () => {
        expect(mocks.messageError).toHaveBeenCalled();
      },
      { timeout: 3000 },
    );
    await nextTick();
    expect(modal.store.state.confirmDisabled).toBe(true);
    await modal.onConfirm?.();
    expect(mocks.createFileConfig).not.toHaveBeenCalled();
  } finally {
    app.unmount();
    host.remove();
  }
}, 15_000);

it('文件配置表单归一化直接拒绝不支持的存储类型、非法配置对象或空白配置名', () => {
  // 不支持的 storage 类型不得静默裁剪为空配置对象
  for (const badStorage of [999, 0, Number.NaN, 'abc', undefined]) {
    expect(() =>
      normalizeFileConfigValues({
        config: { domain: 'https://files.example.test' },
        name: '异常存储',
        storage: badStorage,
      }),
    ).toThrow('不支持的存储类型');
  }

  // config 非普通对象直接报错
  for (const badConfig of [null, undefined, [], 'not-object']) {
    expect(() =>
      normalizeFileConfigValues({
        config: badConfig,
        name: '异常配置',
        storage: 1,
      }),
    ).toThrow('存储配置参数无效');
  }

  // name 缺失、非字符串或仅空白直接报错，不伪造空字符串提交
  for (const badName of [undefined, null, '', '   ', 123]) {
    expect(() =>
      normalizeFileConfigValues({
        config: { domain: 'https://files.example.test' },
        name: badName,
        storage: 1,
      }),
    ).toThrow('配置名称不能为空');
  }

  // 合法配置正确裁剪并去除 name 首尾空白
  const normalized = normalizeFileConfigValues({
    config: {
      domain: 'https://files.example.test',
      extraIgnored: 'x',
    },
    name: '  数据库主存储  ',
    remark: '  备注  ',
    storage: 1,
  });
  expect(normalized).toEqual({
    config: { domain: 'https://files.example.test' },
    name: '数据库主存储',
    remark: '备注',
    storage: 1,
  });
});

it('文件配置表单归一化要求 storage 为受支持整数 number，拒绝布尔值与数字字符串', () => {
  for (const invalidStorage of [
    true,
    false,
    '1',
    '20',
    1.5,
    Number.POSITIVE_INFINITY,
    null,
    {},
    [],
  ]) {
    expect(() =>
      normalizeFileConfigValues({
        config: { domain: 'https://files.example.test' },
        name: '类型异常存储',
        storage: invalidStorage,
      }),
    ).toThrow('不支持的存储类型');
  }

  const normalized = normalizeFileConfigValues({
    config: { domain: 'https://files.example.test' },
    name: '合法整数存储',
    storage: 1,
  });
  expect(normalized.storage).toBe(1);
});
