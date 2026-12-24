import { createApp, h, nextTick, ref } from 'vue';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import UserSelectFormField from '../../dushan-frontend/apps/web-ele/src/components/user-select/user-select-form-field.vue';
import { createMemberSelectPorts } from '../../dushan-frontend/apps/web-ele/src/services/user-select/ports';

const { get } = vi.hoisted(() => ({
  get: vi.fn(),
}));

vi.mock('#/api/request', () => ({ requestClient: { get } }));

const disposers: Array<() => void> = [];

afterEach(() => {
  for (const dispose of disposers.splice(0)) dispose();
  vi.clearAllMocks();
});

function mount(render: () => ReturnType<typeof h>) {
  const container = document.createElement('div');
  document.body.append(container);
  const app = createApp({ render });
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => errors.push(error);
  app.mount(container);
  disposers.push(() => {
    app.unmount();
    container.remove();
  });
  return { container, errors };
}

function makeIds(count: number, start = 10_001) {
  return Array.from({ length: count }, (_, index) => String(start + index));
}

describe('会员选择器端口：禁用状态回显标识', () => {
  it('回显已禁用会员时为展示名称附加已禁用标识，启用会员保持原样', async () => {
    const ports = createMemberSelectPorts();
    const controller = new AbortController();

    get.mockResolvedValueOnce([
      { id: '201', mobile: '138****5678', nickname: '会员甲', status: 1 },
      { id: '203', mobile: '139****4444', nickname: '历史禁用会员', status: 0 },
      { id: '204', mobile: '139****5555', nickname: null, status: 0 },
      { id: '205', mobile: null, nickname: null, status: 0 },
    ]);

    const records = await ports.selected(
      ['201', '203', '204', '205'],
      controller.signal,
    );
    expect(records).toEqual([
      { description: '138****5678', id: '201', label: '会员甲' },
      {
        description: '139****4444',
        id: '203',
        label: '历史禁用会员（已禁用）',
      },
      {
        description: '139****5555',
        id: '204',
        label: '139****5555（已禁用）',
      },
      { description: '', id: '205', label: '205（已禁用）' },
    ]);
  });

  it('表单控件与重开弹窗回显已禁用历史会员时展示已禁用标识且无报错', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/simple-list-by-ids') {
        return [
          { id: '201', mobile: '138****5678', nickname: '会员甲', status: 1 },
          {
            id: '203',
            mobile: '139****4444',
            nickname: '历史禁用会员',
            status: 0,
          },
        ];
      }
      if (url === '/member/user/simple-page') {
        return {
          items: [
            { id: '201', mobile: '138****5678', nickname: '会员甲', status: 1 },
          ],
          total: 1,
        };
      }
      return [];
    });

    const ports = createMemberSelectPorts();
    const { container, errors } = mount(() =>
      h(UserSelectFormField, {
        modelValue: ['201', '203'],
        multiple: true,
        ports,
        showDeptFilter: false,
      }),
    );

    await vi.waitFor(
      () => {
        expect(container.textContent).toContain('会员甲');
        expect(container.textContent).toContain('历史禁用会员（已禁用）');
      },
      { timeout: 5000 },
    );
    expect(container.querySelector('[role="alert"]')).toBeNull();

    container.querySelector<HTMLElement>('[role="button"]')!.click();
    await nextTick();
    await vi.waitFor(
      () => {
        const dialog = document.querySelector('.user-select-dialog');
        expect(dialog?.textContent).toContain('历史禁用会员（已禁用）');
      },
      { timeout: 5000 },
    );
    expect(document.querySelector('[role="dialog"] [role="alert"]')).toBeNull();
    expect(errors).toEqual([]);
  });
});

describe('会员选择器端口：超过 100 人按 100 分片依次回显', () => {
  it('205 个编号按 100、100、5 依次请求并合并结果，不并发越批', async () => {
    const ports = createMemberSelectPorts();
    const controller = new AbortController();
    const ids = makeIds(205);
    let inFlight = 0;
    let maxInFlight = 0;
    const requestedBatches: string[][] = [];

    get.mockImplementation(
      async (
        url: string,
        config: { params: { ids: string[] }; signal: AbortSignal },
      ) => {
        expect(url).toBe('/member/user/simple-list-by-ids');
        expect(config.signal).toBe(controller.signal);
        inFlight += 1;
        maxInFlight = Math.max(maxInFlight, inFlight);
        requestedBatches.push([...config.params.ids]);
        await Promise.resolve();
        inFlight -= 1;
        return config.params.ids.map((id) => ({
          id,
          mobile: `138****${id.slice(-4)}`,
          nickname: `会员${id}`,
          status: id === '10150' ? 0 : 1,
        }));
      },
    );

    const records = (await ports.selected(ids, controller.signal)) as Array<{
      description: string;
      id: string;
      label: string;
    }>;

    expect(maxInFlight).toBe(1);
    expect(requestedBatches.map((batch) => batch.length)).toEqual([
      100, 100, 5,
    ]);
    expect(requestedBatches.flat()).toEqual(ids);
    expect(records).toHaveLength(205);
    expect(records[0]).toEqual({
      description: '138****0001',
      id: '10001',
      label: '会员10001',
    });
    expect(records[149]).toEqual({
      description: '138****0150',
      id: '10150',
      label: '会员10150（已禁用）',
    });
    expect(records[204]).toEqual({
      description: '138****0205',
      id: '10205',
      label: '会员10205',
    });
  });

  it('恰好 100 人单批请求；signal 中止时停止后续分片请求', async () => {
    const ports = createMemberSelectPorts();

    // 恰好 100 人仅发 1 次请求
    const exactController = new AbortController();
    const exactIds = makeIds(100);
    get.mockResolvedValueOnce(
      exactIds.map((id) => ({
        id,
        mobile: '138****0000',
        nickname: `会员${id}`,
        status: 1,
      })),
    );
    const exactResult = await ports.selected(exactIds, exactController.signal);
    expect(get).toHaveBeenCalledTimes(1);
    expect(exactResult).toHaveLength(100);

    // 调用前已中止：不发任何请求
    get.mockClear();
    const preAborted = new AbortController();
    preAborted.abort();
    await expect(
      ports.selected(makeIds(150), preAborted.signal),
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(get).not.toHaveBeenCalled();

    // 第一批进行中中止：不再发起第二批
    const midAborted = new AbortController();
    const firstBatch = Promise.withResolvers<
      Array<{ id: string; mobile: string; nickname: string; status: number }>
    >();
    get.mockImplementationOnce(() => firstBatch.promise);

    const pending = ports.selected(makeIds(150), midAborted.signal);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-list-by-ids', {
      params: { ids: makeIds(100) },
      paramsSerializer: 'repeat',
      signal: midAborted.signal,
    });
    midAborted.abort();
    firstBatch.resolve(
      makeIds(100).map((id) => ({
        id,
        mobile: '138****0000',
        nickname: `会员${id}`,
        status: 1,
      })),
    );
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('选中 105 名会员时表单回显、重开弹窗与删减确认全部正常且确认按钮不锁死', async () => {
    const initialIds = makeIds(105);
    const value = ref<string[]>(initialIds);
    const listBatchSizes: number[] = [];

    get.mockImplementation(
      async (url: string, config?: { params?: { ids?: string[] } }) => {
        if (url === '/member/user/simple-list-by-ids') {
          const batchIds = config?.params?.ids ?? [];
          listBatchSizes.push(batchIds.length);
          if (batchIds.length > 100) {
            throw new BusinessError(
              {
                code: 400,
                data: null,
                error: null,
                message: '单次最多查询 100 个会员编号',
              },
              {},
            );
          }
          return batchIds.map((id) => ({
            id,
            mobile: `138****${id.slice(-4)}`,
            nickname: `会员${id}`,
            status: id === '10105' ? 0 : 1,
          }));
        }
        if (url === '/member/user/simple-page') {
          return {
            items: [
              {
                id: '10001',
                mobile: '138****0001',
                nickname: '会员10001',
                status: 1,
              },
            ],
            total: 1,
          };
        }
        return [];
      },
    );

    const ports = createMemberSelectPorts();
    const { container, errors } = mount(() =>
      h(UserSelectFormField, {
        modelValue: value.value,
        multiple: true,
        'onUpdate:modelValue': (next) => {
          value.value = next as string[];
        },
        ports,
        showDeptFilter: false,
      }),
    );

    await vi.waitFor(
      () => {
        expect(container.textContent).toContain('会员10001');
        expect(container.textContent).toContain('会员10105（已禁用）');
      },
      { timeout: 5000 },
    );
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(listBatchSizes).toEqual([100, 5]);

    // 重新打开弹窗：回显全部 105 人且确认按钮可用
    container.querySelector<HTMLElement>('[role="button"]')!.click();
    await nextTick();
    await vi.waitFor(
      () => {
        const dialog = document.querySelector('.user-select-dialog');
        expect(dialog?.textContent).toContain('会员10001');
        expect(dialog?.textContent).toContain('会员10105（已禁用）');
        const confirmButton = document.querySelector<HTMLButtonElement>(
          '[role="dialog"] .el-dialog__footer .el-button--primary',
        );
        expect(confirmButton).not.toBeNull();
        expect(confirmButton?.disabled).toBe(false);
      },
      { timeout: 5000 },
    );
    expect(document.querySelector('[role="dialog"] [role="alert"]')).toBeNull();
    expect(listBatchSizes).toEqual([100, 5, 100, 5]);

    // 在弹窗中移除已禁用的第 105 名会员并确认
    const tags = [
      ...document.querySelectorAll<HTMLElement>(
        '.user-select-dialog .el-tag',
      ),
    ];
    const disabledTag = tags.find((tag) =>
      tag.textContent?.includes('会员10105（已禁用）'),
    );
    expect(disabledTag).toBeDefined();
    disabledTag!.querySelector<HTMLElement>('.el-tag__close')!.click();
    await nextTick();

    document
      .querySelector<HTMLButtonElement>(
        '[role="dialog"] .el-dialog__footer .el-button--primary',
      )!
      .click();
    await vi.waitFor(() => expect(value.value).toHaveLength(104), {
      timeout: 5000,
    });
    expect(value.value).not.toContain('10105');
    expect(errors).toEqual([]);
  });
});
