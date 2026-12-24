import { createApp, h, nextTick } from 'vue';

import { setupI18n } from '@vben/locales';
import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { getConfigDataPage } from '#/api/infra/config/data';
import { getOnlineList } from '#/api/infra/online';
import { getMemberPointRecordPage } from '#/api/member/point-record';
import { getMemberSegmentUserIds } from '#/api/member/segment';
import { getDictDataPage } from '#/api/system/dict/data';
import { getNoticePage } from '#/api/system/notification/notice';
import { getPostPage } from '#/api/system/post';
import OnlineDevices from '#/views/_core/profile/modules/online-devices.vue';
import ImportTable from '#/views/infra/codegen/modules/import-table.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const WAIT_TIMEOUT = 3_000;
const TEST_TIMEOUT = 15_000;

function withTimeout<T>(
  promise: Promise<T>,
  label: string,
  ms = WAIT_TIMEOUT,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([
    promise,
    new Promise<never>((_resolve, reject) => {
      timer = setTimeout(() => {
        reject(new Error(`等待超时（${ms}ms）：${label}`));
      }, ms);
    }),
  ]).finally(() => {
    if (timer !== undefined) {
      clearTimeout(timer);
    }
  });
}

const apiMocks = vi.hoisted(() => ({
  createCodegenList: vi.fn(),
  get: vi.fn(),
  getDataSourceConfigListByStatus: vi.fn(),
  getSchemaTableList: vi.fn(),
  getUserOnlineDevices: vi.fn(),
  kickoutOnlineDevice: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    delete: vi.fn(),
    download: vi.fn(),
    get: apiMocks.get,
    post: vi.fn(),
    put: vi.fn(),
  },
}));
vi.mock('#/api/core/profile', () => ({
  getUserOnlineDevices: apiMocks.getUserOnlineDevices,
  kickoutOnlineDevice: apiMocks.kickoutOnlineDevice,
}));
vi.mock('#/api/infra/data-source-config', () => ({
  getDataSourceConfigListByStatus: apiMocks.getDataSourceConfigListByStatus,
}));
vi.mock('#/api/infra/codegen', () => ({
  createCodegenList: apiMocks.createCodegenList,
  getSchemaTableList: apiMocks.getSchemaTableList,
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
});

async function mountRealGrid(options: {
  pagerEnabled?: boolean;
  query: (...args: any[]) => Promise<any>;
  querySuccess?: () => unknown;
}) {
  await initComponentAdapter();
  await initSetupVbenForm();

  const [Grid, gridApi] = useVbenVxeGrid<{ id: string; name: string }>({
    gridOptions: {
      columns: [
        { field: 'id', title: '编号' },
        { field: 'name', title: '名称' },
      ],
      height: 300,
      pagerConfig:
        options.pagerEnabled === false ? { enabled: false } : { pageSize: 10 },
      proxyConfig: {
        ajax: {
          query: options.query,
          querySuccess: options.querySuccess,
        },
        autoLoad: false,
      },
      rowConfig: { keyField: 'id' },
    },
  });

  const pinia = createPinia();
  const app = createApp({ render: () => h(Grid) });
  app.use(pinia);
  await setupI18n(app);

  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  await nextTick();
  await nextTick();
  return { gridApi, host };
}

describe('分页接口解码与表格代理协议校验', () => {
  it.each([
    ['缺少 total', { items: [{ id: '1' }] }],
    ['缺少 items', { total: 1 }],
    ['历史 list 字段', { list: [{ id: '1' }], total: 1 }],
    ['total 为字符串', { items: [], total: '10' }],
    ['total 为负数', { items: [], total: -1 }],
    ['total 为小数', { items: [], total: 1.5 }],
    ['空响应 null', null],
    ['非对象数组', [{ id: '1' }]],
  ])(
    '分页 API 收到异常结构（%s）时立即报错',
    async (_label, badPayload) => {
      apiMocks.get.mockResolvedValue(badPayload);

      await expect(
        withTimeout(getPostPage({ page: 1, pageSize: 10 }), 'getPostPage'),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(
          getDictDataPage({ page: 1, pageSize: 10 }),
          'getDictDataPage',
        ),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(
          getConfigDataPage({ page: 1, pageSize: 10 }),
          'getConfigDataPage',
        ),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(getOnlineList({ page: 1, pageSize: 10 }), 'getOnlineList'),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(getNoticePage({ page: 1, pageSize: 10 }), 'getNoticePage'),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(
          getMemberPointRecordPage({ page: 1, pageSize: 10, userId: '1' }),
          'getMemberPointRecordPage',
        ),
      ).rejects.toThrow(/分页响应/);
      await expect(
        withTimeout(
          getMemberSegmentUserIds({ id: '1', page: 1, pageSize: 10 }),
          'getMemberSegmentUserIds',
        ),
      ).rejects.toThrow(/分页响应/);
    },
    TEST_TIMEOUT,
  );

  it(
    '分页 API 接受零总数空页与越界空页并保留真实总数',
    async () => {
      apiMocks.get.mockResolvedValueOnce({ items: [], total: 0 });
      expect(
        await withTimeout(getPostPage({ page: 1, pageSize: 10 }), 'zero page'),
      ).toEqual({
        items: [],
        total: 0,
      });

      apiMocks.get.mockResolvedValueOnce({ items: [], total: 42 });
      expect(
        await withTimeout(
          getPostPage({ page: 99, pageSize: 10 }),
          'out-of-range page',
        ),
      ).toEqual({
        items: [],
        total: 42,
      });
    },
    TEST_TIMEOUT,
  );

  it.each(['同步抛错', '异步拒绝'])(
    '成功钩子%s时查询返回失败且下一次请求仍可成功',
    async (mode) => {
      const error = new Error('hook rejected');
      const querySuccess = vi.fn().mockImplementationOnce(() => {
        if (mode === '同步抛错') throw error;
        return Promise.resolve().then(() => {
          throw error;
        });
      });
      const { gridApi } = await mountRealGrid({
        query: async () => ({ items: [], total: 0 }),
        querySuccess,
      });

      const failed = await withTimeout(gridApi.query(), 'querySuccess');
      expect(querySuccess).toHaveBeenCalledOnce();
      expect(failed).toEqual({ error, outcome: 'failed', status: false });
      expect(gridApi.isQueryBusy()).toBe(false);
      await expect(withTimeout(gridApi.reload(), 'reload')).resolves.toEqual({
        outcome: 'succeeded',
        status: true,
      });
    },
    TEST_TIMEOUT,
  );

  it(
    '后发查询先完成时，迟到的成功钩子失败仅结算自己的请求',
    async () => {
      const { promise, reject } = Promise.withResolvers<void>();
      const querySuccess = vi
        .fn()
        .mockImplementationOnce(() => withTimeout(promise, 'delayed hook'));
      const { gridApi } = await mountRealGrid({
        query: async () => ({ items: [], total: 0 }),
        querySuccess,
      });
      const first = withTimeout(gridApi.query(), 'first query');
      await vi.waitFor(() => expect(querySuccess).toHaveBeenCalledOnce(), {
        timeout: WAIT_TIMEOUT,
      });
      const error = new Error('delayed hook');
      const second = await withTimeout(gridApi.reload(), 'second query');
      reject(error);
      expect(await first).toEqual({ error, outcome: 'failed', status: false });
      expect(second).toEqual({ outcome: 'succeeded', status: true });
    },
    TEST_TIMEOUT,
  );

  it(
    '代理在成功钩子之后抛错时不得返回成功',
    async () => {
      const { gridApi } = await mountRealGrid({
        query: async () => ({ items: [], total: 0 }),
      });
      const error = new Error('commit rejected');
      const commit = gridApi.grid.commitProxy.bind(gridApi.grid);
      vi.spyOn(gridApi.grid, 'commitProxy').mockImplementationOnce(async () => {
        await commit('query');
        throw error;
      });

      await expect(
        withTimeout(gridApi.query(), 'commitProxy'),
      ).resolves.toEqual({
        error,
        outcome: 'failed',
        status: false,
      });
    },
    TEST_TIMEOUT,
  );

  it(
    '分页表格接受正常页与零总数空页，拒绝缺总数/历史 list/空响应且不覆盖旧行',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      const query = vi.fn();
      const { gridApi } = await mountRealGrid({ query });

      // 1. 正常页
      query.mockResolvedValueOnce({
        items: [
          { id: '101', name: '第一条' },
          { id: '102', name: '第二条' },
        ],
        total: 25,
      });
      const validOutcome = await withTimeout(
        gridApi.query(),
        'valid page query',
      );
      expect(validOutcome).toMatchObject({ outcome: 'succeeded', status: true });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['101', '102']);
      expect(gridApi.grid.getProxyInfo()?.pager.total).toBe(25);
      expect(errorSpy).not.toHaveBeenCalled();

      // 2. 缺 total：拒绝且保留旧行并提示错误
      query.mockResolvedValueOnce({
        items: [{ id: '999', name: '缺总数' }],
      });
      const missingTotalOutcome = await withTimeout(
        gridApi.query(),
        'missing total query',
      );
      expect(missingTotalOutcome).toMatchObject({
        outcome: 'failed',
        status: false,
      });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['101', '102']);
      expect(errorSpy).toHaveBeenCalledTimes(1);

      // 3. 历史 list 字段：拒绝且保留旧行并提示错误
      query.mockResolvedValueOnce({
        list: [{ id: '888', name: '旧格式' }],
        total: 1,
      });
      const legacyListOutcome = await withTimeout(
        gridApi.query(),
        'legacy list query',
      );
      expect(legacyListOutcome).toMatchObject({
        outcome: 'failed',
        status: false,
      });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['101', '102']);
      expect(errorSpy).toHaveBeenCalledTimes(2);

      // 4. 空响应 null：拒绝且保留旧行并提示错误
      query.mockResolvedValueOnce(null);
      const nullPageOutcome = await withTimeout(
        gridApi.query(),
        'null page query',
      );
      expect(nullPageOutcome).toMatchObject({
        outcome: 'failed',
        status: false,
      });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['101', '102']);
      expect(errorSpy).toHaveBeenCalledTimes(3);

      // 5. 零总数空页
      query.mockResolvedValueOnce({ items: [], total: 0 });
      const zeroTotalOutcome = await withTimeout(
        gridApi.query(),
        'zero total query',
      );
      expect(zeroTotalOutcome).toMatchObject({
        outcome: 'succeeded',
        status: true,
      });
      expect(gridApi.grid.getTableData().fullData).toEqual([]);
      expect(gridApi.grid.getProxyInfo()?.pager.total).toBe(0);
      expect(errorSpy).toHaveBeenCalledTimes(3);
    },
    TEST_TIMEOUT,
  );

  it(
    '分页表格遇到真实越界空页时自动补查落回有效末页并同步数据，且避免无限循环',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      const requestedPages: number[] = [];
      let mode: 'loop-empty' | 'shrink-to-5' | 'shrink-to-25' = 'shrink-to-5';
      const query = vi.fn(async ({ page }) => {
        requestedPages.push(page.currentPage);
        if (requestedPages.length === 1) {
          return { items: [{ id: 'init-1', name: '初始首页' }], total: 50 };
        }
        if (mode === 'shrink-to-5') {
          if (page.currentPage === 4) {
            return { items: [], total: 5 };
          }
          return { items: [{ id: 'p1-fresh', name: '缩减后第1页' }], total: 5 };
        }
        if (mode === 'shrink-to-25') {
          if (page.currentPage === 4) {
            return { items: [], total: 25 };
          }
          if (page.currentPage === 3) {
            return {
              items: [{ id: 'p3-fresh', name: '缩减后第3页' }],
              total: 25,
            };
          }
          return { items: [{ id: 'p1-other', name: '其他页' }], total: 50 };
        }
        return { items: [], total: 5 };
      });

      const { gridApi, host } = await mountRealGrid({ query });
      await withTimeout(gridApi.query(), 'initial total=50 query');
      expect(gridApi.grid.getCurrentPage()).toBe(1);

      const pagerBtn = (pageNum: string) =>
        [...host.querySelectorAll<HTMLElement>('.vxe-pager--num-btn')].find(
          (btn) => btn.textContent?.trim() === pageNum,
        )!;

      // 场景 1：总数从 50 缩减到 5，点击第 4 页收到越界空页 -> 自动回落并补查第 1 页，不陷入空表死状态
      pagerBtn('4').click();
      await vi.waitFor(
        () => {
          expect(requestedPages).toEqual([1, 4, 1]);
          expect(gridApi.grid.getCurrentPage()).toBe(1);
          expect(gridApi.grid.getProxyInfo()?.pager.total).toBe(5);
          expect(
            gridApi.grid.getTableData().fullData.map((row) => row.id),
          ).toEqual(['p1-fresh']);
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 场景 2：恢复 50 条后总数缩减为 25（共 3 页），点击第 4 页收到越界空页 -> 自动补查第 3 页
      requestedPages.length = 0;
      mode = 'shrink-to-25';
      await withTimeout(gridApi.reload(), 'reload total=50');
      expect(gridApi.grid.getProxyInfo()?.pager.total).toBe(50);

      pagerBtn('4').click();
      await vi.waitFor(
        () => {
          expect(requestedPages).toEqual([1, 4, 3]);
          expect(gridApi.grid.getCurrentPage()).toBe(3);
          expect(gridApi.grid.getProxyInfo()?.pager.total).toBe(25);
          expect(
            gridApi.grid.getTableData().fullData.map((row) => row.id),
          ).toEqual(['p3-fresh']);
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 场景 3：防循环保护——若钳制后的合法末页仍返回空数组，仅补查一次即停止
      requestedPages.length = 0;
      mode = 'loop-empty';
      await withTimeout(gridApi.reload(), 'reload total=50 for anti-loop');
      pagerBtn('4').click();
      await vi.waitFor(
        () => {
          expect(requestedPages).toEqual([1, 4, 1]);
          expect(gridApi.grid.getCurrentPage()).toBe(1);
        },
        { timeout: WAIT_TIMEOUT },
      );
      await nextTick();
      await nextTick();
      expect(requestedPages).toEqual([1, 4, 1]);
      expect(errorSpy).not.toHaveBeenCalled();
    },
    TEST_TIMEOUT,
  );

  it(
    '非分页表格只接受数组，拒绝历史 list 包装或分页对象',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      const query = vi.fn();
      const { gridApi } = await mountRealGrid({ pagerEnabled: false, query });

      query.mockResolvedValueOnce([{ id: '201', name: '列表项' }]);
      await withTimeout(gridApi.query(), 'non-paginated array query');
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['201']);
      expect(errorSpy).not.toHaveBeenCalled();

      query.mockResolvedValueOnce({
        list: [{ id: '202', name: '旧包装' }],
        total: 1,
      });
      await withTimeout(gridApi.query(), 'non-paginated legacy list');
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['201']);
      expect(errorSpy).toHaveBeenCalledTimes(1);

      query.mockResolvedValueOnce({ items: [], total: 0 });
      await withTimeout(gridApi.query(), 'non-paginated page object');
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['201']);
      expect(errorSpy).toHaveBeenCalledTimes(2);
    },
    TEST_TIMEOUT,
  );

  it(
    '在线设备页与导入表弹窗走原生数组路径，并拒绝历史 list/total 包装或非数组响应',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      await initComponentAdapter();
      await initSetupVbenForm();

      // 1. 在线设备页：正例数组正常渲染
      apiMocks.getUserOnlineDevices.mockResolvedValueOnce([
        {
          browser: 'Chrome',
          deviceName: '测试设备',
          ipAddress: '127.0.0.1',
          isCurrent: true,
          loginLocation: '本地',
          loginTime: '2026-12-13T10:00:00Z',
          online: true,
          os: 'Windows',
          tokenId: 'tok-1',
        },
      ]);

      const devicesHost = document.createElement('div');
      document.body.append(devicesHost);
      const devicesApp = createApp(OnlineDevices);
      devicesApp.use(createPinia());
      await setupI18n(devicesApp);
      devicesApp.mount(devicesHost);
      onTestFinished(() => {
        devicesApp.unmount();
        devicesHost.remove();
      });

      await vi.waitFor(
        () => {
          expect(apiMocks.getUserOnlineDevices).toHaveBeenCalledTimes(1);
          expect(devicesHost.textContent).toContain('测试设备');
        },
        { timeout: WAIT_TIMEOUT },
      );
      expect(errorSpy).not.toHaveBeenCalled();

      // 2. 在线设备页：反例历史 { list, total } 包装必须报错，不得按成功空表处理
      apiMocks.getUserOnlineDevices.mockResolvedValueOnce({
        list: [{ deviceName: '非法包装设备', tokenId: 'tok-bad' }],
        total: 1,
      });
      const badDevicesHost = document.createElement('div');
      document.body.append(badDevicesHost);
      const badDevicesApp = createApp(OnlineDevices);
      badDevicesApp.use(createPinia());
      await setupI18n(badDevicesApp);
      badDevicesApp.mount(badDevicesHost);
      onTestFinished(() => {
        badDevicesApp.unmount();
        badDevicesHost.remove();
      });

      await vi.waitFor(
        () => {
          expect(apiMocks.getUserOnlineDevices).toHaveBeenCalledTimes(2);
          expect(errorSpy).toHaveBeenCalledTimes(1);
        },
        { timeout: WAIT_TIMEOUT },
      );
      expect(badDevicesHost.textContent).not.toContain('非法包装设备');

      // 3. 导入表弹窗：正例数组正常渲染
      apiMocks.getDataSourceConfigListByStatus.mockResolvedValue([
        { id: '1', name: '主库' },
      ]);
      apiMocks.getSchemaTableList.mockResolvedValueOnce([
        { comment: '业务表', name: 'biz_order' },
      ]);

      const [Modal, modal] = useVbenModal({ connectedComponent: ImportTable });
      const importHost = document.createElement('div');
      document.body.append(importHost);
      const importApp = createApp({ render: () => h(Modal) });
      importApp.use(createPinia());
      await setupI18n(importApp);
      importApp.mount(importHost);
      onTestFinished(() => {
        importApp.unmount();
        importHost.remove();
      });

      modal.open();
      await vi.dynamicImportSettled();
      await vi.waitFor(
        () => {
          expect(apiMocks.getSchemaTableList).toHaveBeenCalledTimes(1);
          expect(document.body.textContent).toContain('biz_order');
        },
        { timeout: WAIT_TIMEOUT },
      );
      expect(errorSpy).toHaveBeenCalledTimes(1);

      // 4. 导入表弹窗：反例历史 { list, total } 包装必须报错且不伪装成功
      await withTimeout(modal.close(), 'close valid import modal');
      errorSpy.mockClear();
      apiMocks.getSchemaTableList.mockClear();
      apiMocks.getSchemaTableList.mockResolvedValue({
        list: [{ comment: '非法包装表', name: 'bad_order' }],
        total: 1,
      });

      const [BadModal, badModal] = useVbenModal({
        connectedComponent: ImportTable,
      });
      const badImportHost = document.createElement('div');
      document.body.append(badImportHost);
      const badImportApp = createApp({ render: () => h(BadModal) });
      badImportApp.use(createPinia());
      await setupI18n(badImportApp);
      badImportApp.mount(badImportHost);
      onTestFinished(() => {
        badImportApp.unmount();
        badImportHost.remove();
      });

      badModal.open();
      await vi.waitFor(
        () => {
          expect(apiMocks.getSchemaTableList).toHaveBeenCalled();
          expect(errorSpy).toHaveBeenCalled();
        },
        { timeout: WAIT_TIMEOUT },
      );
      expect(document.body.textContent).not.toContain('bad_order');
    },
    TEST_TIMEOUT,
  );
});
