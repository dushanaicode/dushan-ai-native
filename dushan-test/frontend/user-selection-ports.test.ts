import { createApp, h } from 'vue';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import UserSelectFormField from '../../dushan-frontend/apps/web-ele/src/components/user-select/user-select-form-field.vue';
import { createUserSelectPorts } from '../../dushan-frontend/apps/web-ele/src/services/user-select/ports';

const stubs = vi.hoisted(() => ({
  get: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    get: stubs.get,
  },
}));

const disposers: Array<() => void> = [];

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

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  for (const dispose of disposers.splice(0)) dispose();
  vi.restoreAllMocks();
});

describe('用户选择端口精简分页与批量已选回显的缺失及异常处理', () => {
  it('已选名单含一个正常用户与一个已删除或无权查看用户时，批量精简回显正常展示前者并明确标出后者', async () => {
    stubs.get.mockImplementation(
      async (
        url: string,
        config?: { params?: { ids?: string[] }; paramsSerializer?: string },
      ) => {
        if (url === '/system/user/simple-list-by-ids') {
          expect(config?.paramsSerializer).toBe('repeat');
          expect(config?.params?.ids).toEqual(['101', '404']);
          return [
            {
              deptId: '10',
              deptName: '研发部',
              id: '101',
              nickname: '正常员工',
            },
          ];
        }
        throw new Error(`unexpected url: ${url}`);
      },
    );

    const onError = vi.fn();
    const { container, errors } = mount(() =>
      h(UserSelectFormField, {
        modelValue: ['101', '404'],
        multiple: true,
        onError,
        ports: createUserSelectPorts(),
      }),
    );

    await vi.waitFor(() => {
      expect(container.textContent).toContain('正常员工');
      expect(container.textContent).toContain('404（已删除或无权查看）');
    });
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(onError).not.toHaveBeenCalled();
    expect(errors).toEqual([]);
  });

  it('超过单批上限时按 100 条分批请求精简回显接口并保持输入顺序，分页列表调用精简分页端点', async () => {
    const batches: string[][] = [];
    stubs.get.mockImplementation(
      async (
        url: string,
        config?: {
          params?: {
            deptId?: string;
            ids?: string[];
            keyword?: string;
            page?: number;
            pageSize?: number;
          };
          paramsSerializer?: string;
        },
      ) => {
        if (url === '/system/user/simple-list-by-ids') {
          expect(config?.paramsSerializer).toBe('repeat');
          const ids = config?.params?.ids ?? [];
          batches.push([...ids]);
          return ids
            .filter((id) => id !== '103')
            .map((id) => ({
              deptId: '10',
              deptName: '研发部',
              id,
              nickname: `员工${id}`,
            }));
        }
        if (url === '/system/user/simple-page') {
          expect(config?.params).toEqual({
            deptId: '10',
            keyword: '研发',
            page: 1,
            pageSize: 20,
          });
          return {
            items: [
              {
                deptId: '10',
                deptName: '研发部',
                id: '101',
                nickname: '正常员工',
              },
            ],
            total: 1,
          };
        }
        throw new Error(`unexpected url: ${url}`);
      },
    );

    const ports = createUserSelectPorts();
    const allIds = Array.from({ length: 105 }, (_, index) =>
      String(index + 1),
    );
    const records = await ports.selected(allIds, new AbortController().signal);
    expect(batches.map((batch) => batch.length)).toEqual([100, 5]);
    expect(records).toHaveLength(105);
    expect(records[0]).toEqual({
      description: '研发部',
      id: '1',
      label: '员工1',
    });
    expect(records[102]).toEqual({
      description: '已删除或无权查看',
      id: '103',
      label: '103（已删除或无权查看）',
    });
    expect(records[104]).toEqual({
      description: '研发部',
      id: '105',
      label: '员工105',
    });

    const page = await ports.users(
      { deptId: '10', keyword: ' 研发 ', page: 1, pageSize: 20 },
      new AbortController().signal,
    );
    expect(page).toEqual({
      items: [{ description: '研发部', id: '101', label: '正常员工' }],
      total: 1,
    });
  });

  it('遇到服务端业务异常、网络错误或非法结构响应时整体报错，绝不静默降级为缺失', async () => {
    const serverFailure = new BusinessError(
      { code: 500, data: null, error: null, message: '服务内部异常' },
      {},
    );
    stubs.get.mockImplementation(
      async (url: string, config?: { params?: { ids?: string[] } }) => {
        if (url !== '/system/user/simple-list-by-ids') {
          throw new Error(`unexpected url: ${url}`);
        }
        const ids = config?.params?.ids ?? [];
        if (ids.includes('500')) {
          throw serverFailure;
        }
        if (ids.includes('502')) {
          throw new Error('Network Error');
        }
        if (ids.includes('999')) {
          return [{ nickname: '缺少编号的非法响应' }];
        }
        throw new Error(`unexpected ids: ${ids.join(',')}`);
      },
    );

    const ports = createUserSelectPorts();
    await expect(
      ports.selected(['101', '500'], new AbortController().signal),
    ).rejects.toBe(serverFailure);
    await expect(
      ports.selected(['101', '502'], new AbortController().signal),
    ).rejects.toThrow('Network Error');
    await expect(
      ports.selected(['101', '999'], new AbortController().signal),
    ).rejects.toThrow('用户精简列表响应格式无效');

    const onError = vi.fn();
    const { container } = mount(() =>
      h(UserSelectFormField, {
        modelValue: ['101', '500'],
        multiple: true,
        onError,
        ports,
      }),
    );
    await vi.waitFor(() => {
      expect(container.querySelector('[role="alert"]')?.textContent).toContain(
        '服务内部异常',
      );
    });
    expect(onError).toHaveBeenCalledWith(serverFailure);
  });
});
