import { createApp, h, nextTick, ref } from 'vue';

import { setupI18n } from '@vben/locales';
import { useAccessStore } from '@vben/stores';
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
import ConfigDataGrid from '#/views/infra/config/modules/data-grid.vue';
import DictDataGrid from '#/views/system/dict/modules/data-grid.vue';

import { signedInSession } from './session-fixture';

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

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

const mocks = vi.hoisted(() => ({
  deleteConfigData: vi.fn(),
  deleteConfigDataList: vi.fn(),
  deleteDictData: vi.fn(),
  deleteDictDataList: vi.fn(),
  exportConfigData: vi.fn(),
  exportDictData: vi.fn(),
  getConfigDataPage: vi.fn(),
  getDictDataPage: vi.fn(),
  getExportConfigDataFields: vi.fn(),
  getExportDictDataFields: vi.fn(),
  updateDictDataStatus: vi.fn(),
}));

vi.mock('#/api/system/dict/data', () => ({
  deleteDictData: mocks.deleteDictData,
  deleteDictDataList: mocks.deleteDictDataList,
  exportDictData: mocks.exportDictData,
  getDictDataPage: mocks.getDictDataPage,
  getExportDictDataFields: mocks.getExportDictDataFields,
  updateDictDataStatus: mocks.updateDictDataStatus,
}));
vi.mock('#/api/infra/config/data', () => ({
  deleteConfigData: mocks.deleteConfigData,
  deleteConfigDataList: mocks.deleteConfigDataList,
  exportConfigData: mocks.exportConfigData,
  getConfigDataPage: mocks.getConfigDataPage,
  getExportConfigDataFields: mocks.getExportConfigDataFields,
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '启用',
    getDictOptions: () => [],
    invalidate: vi.fn(),
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getExportDictDataFields.mockResolvedValue([
    { field: 'id', title: '编号' },
  ]);
  mocks.getExportConfigDataFields.mockResolvedValue([
    { field: 'id', title: '编号' },
  ]);
  mocks.exportDictData.mockResolvedValue(new Blob(['xlsx']));
  mocks.exportConfigData.mockResolvedValue(new Blob(['xlsx']));
});

describe('表格忙态保留最后查询、翻页恢复、响应式属性与主从切换一致性', () => {
  it(
    'Grid 渲染时保持 props/attrs 响应式同步，且 attrs 优先于未传 props',
    async () => {
      await initComponentAdapter();
      await initSetupVbenForm();

      const [Grid] = useVbenVxeGrid<{ id: string }>({
        gridOptions: {
          columns: [{ field: 'id', title: '编号' }],
          height: 200,
        },
      });

      const title = ref('初始标题');
      const cls = ref('cls-a');
      const app = createApp({
        render: () =>
          h(Grid, {
            class: cls.value,
            tableTitle: title.value,
          }),
      });
      app.use(createPinia());
      await setupI18n(app);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      onTestFinished(() => {
        app.unmount();
        host.remove();
      });

      await vi.waitFor(
        () => {
          expect(host.textContent).toContain('初始标题');
          expect(host.firstElementChild?.classList.contains('cls-a')).toBe(
            true,
          );
        },
        { timeout: WAIT_TIMEOUT },
      );

      title.value = '更新后标题';
      cls.value = 'cls-b';
      await nextTick();

      await vi.waitFor(
        () => {
          expect(host.textContent).toContain('更新后标题');
          expect(host.firstElementChild?.classList.contains('cls-b')).toBe(
            true,
          );
          expect(host.firstElementChild?.classList.contains('cls-a')).toBe(
            false,
          );
        },
        { timeout: WAIT_TIMEOUT },
      );
    },
    TEST_TIMEOUT,
  );

  it(
    '忙态下连续搜索只发布最后一次请求，旧响应不得覆盖结果',
    async () => {
      await initComponentAdapter();
      await initSetupVbenForm();

      const reqA = createDeferred<{
        items: { id: string; name: string }[];
        total: number;
      }>();
      const reqC = createDeferred<{
        items: { id: string; name: string }[];
        total: number;
      }>();
      const keywords: string[] = [];

      const [Grid, gridApi] = useVbenVxeGrid<{ id: string; name: string }>({
        formOptions: {
          schema: [
            {
              component: 'Input',
              fieldName: 'keyword',
              label: '关键词',
            },
          ],
        },
        gridOptions: {
          columns: [
            { field: 'id', title: '编号' },
            { field: 'name', title: '名称' },
          ],
          height: 300,
          pagerConfig: { pageSize: 10 },
          proxyConfig: {
            ajax: {
              query: async (_params, formValues) => {
                const kw = String(formValues.keyword ?? '');
                keywords.push(kw);
                if (kw === 'A') return reqA.promise;
                if (kw === 'C') return reqC.promise;
                return { items: [], total: 0 };
              },
            },
            autoLoad: false,
          },
          rowConfig: { keyField: 'id' },
        },
      });

      const app = createApp({ render: () => h(Grid) });
      app.use(createPinia());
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

      // 发起 A，在途时依次提交 B 和 C
      await withTimeout(
        gridApi.formApi.setFieldValue('keyword', 'A'),
        'set keyword A',
      );
      const firstSubmit = gridApi.formApi.submitForm();
      await vi.waitFor(() => expect(keywords).toEqual(['A']), {
        timeout: WAIT_TIMEOUT,
      });

      await withTimeout(
        gridApi.formApi.setFieldValue('keyword', 'B'),
        'set keyword B',
      );
      void gridApi.formApi.submitForm();
      await vi.waitFor(
        () => expect(gridApi.hasPendingProxyRequest()).toBe(true),
        { timeout: WAIT_TIMEOUT },
      );
      await withTimeout(
        gridApi.formApi.setFieldValue('keyword', 'C'),
        'set keyword C',
      );
      const lastSubmit = gridApi.formApi.submitForm();
      await vi.waitFor(
        () =>
          expect(gridApi.formApi.getLatestSubmissionValues()).toMatchObject({
            keyword: 'C',
          }),
        { timeout: WAIT_TIMEOUT },
      );

      // A 延迟返回，不得发布到表格，并立即触发 C（跳过中间的 B）
      reqA.resolve({ items: [{ id: 'a1', name: '旧结果A' }], total: 1 });
      await withTimeout(firstSubmit, 'firstSubmit A');
      await vi.waitFor(() => expect(keywords).toEqual(['A', 'C']), {
        timeout: WAIT_TIMEOUT,
      });
      expect(gridApi.grid.getTableData().fullData).toEqual([]);

      reqC.resolve({ items: [{ id: 'c1', name: '最新结果C' }], total: 1 });
      await withTimeout(lastSubmit, 'lastSubmit C');
      await vi.waitFor(
        () =>
          expect(
            gridApi.grid.getTableData().fullData.map((row) => row.id),
          ).toEqual(['c1']),
        { timeout: WAIT_TIMEOUT },
      );
    },
    TEST_TIMEOUT,
  );

  it(
    '微任务窗口内直接触发的新查询会清空旧排队请求，且同轮 query 不降级待发 reload',
    async () => {
      await initComponentAdapter();
      await initSetupVbenForm();

      const q1 = createDeferred<{ items: { id: string }[]; total: number }>();
      const q3 = createDeferred<{ items: { id: string }[]; total: number }>();
      const calls: Array<{ page: number; tag: string }> = [];

      let triggerDirectInErrorWindow = false;
      const [Grid, gridApi] = useVbenVxeGrid<{ id: string }>({
        gridOptions: {
          columns: [{ field: 'id', title: '编号' }],
          height: 240,
          pagerConfig: { pageSize: 10 },
          proxyConfig: {
            ajax: {
              query: async ({ page }, customValues) => {
                const tag = String(customValues.tag ?? 'default');
                calls.push({ page: page.currentPage, tag });
                if (tag === 'q1') return q1.promise;
                if (tag === 'q3-newer-direct') return q3.promise;
                return { items: [{ id: `row-${tag}` }], total: 50 };
              },
              queryError: () => {
                if (triggerDirectInErrorWindow) {
                  triggerDirectInErrorWindow = false;
                  // q1 被 q2-queued 淘汰进入 queryError；endProxyQuery 已调度微任务 flush，
                  // 此处模拟在该微任务窗口内由外部直接触发更新的 commitProxy
                  void gridApi.grid.commitProxy('query', {
                    tag: 'q3-newer-direct',
                  });
                }
              },
            },
            autoLoad: false,
          },
          rowConfig: { keyField: 'id' },
        },
      });

      const app = createApp({ render: () => h(Grid) });
      app.use(createPinia());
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

      // 1. q1 在途时排队 q2-queued；q1 淘汰后的微任务窗口里直接触发 q3-newer-direct
      triggerDirectInErrorWindow = true;
      const p1 = gridApi.query({ tag: 'q1' });
      await vi.waitFor(() => expect(calls.map((c) => c.tag)).toEqual(['q1']), {
        timeout: WAIT_TIMEOUT,
      });

      const p2 = gridApi.query({ tag: 'q2-queued' });
      q1.resolve({ items: [{ id: 'row-q1' }], total: 50 });
      await withTimeout(p1, 'q1 promise');

      await vi.waitFor(
        () =>
          expect(calls.map((c) => c.tag)).toEqual(['q1', 'q3-newer-direct']),
        { timeout: WAIT_TIMEOUT },
      );

      q3.resolve({ items: [{ id: 'row-q3' }], total: 50 });
      await withTimeout(p2, 'superseded q2 waiter should settle');
      await vi.waitFor(
        () =>
          expect(
            gridApi.grid.getTableData().fullData.map((row) => row.id),
          ).toEqual(['row-q3']),
        { timeout: WAIT_TIMEOUT },
      );
      await nextTick();
      await nextTick();
      // 旧排队请求 q2-queued 绝不能在 q3-newer-direct 完成后倒灌覆盖
      expect(calls.map((c) => c.tag)).toEqual(['q1', 'q3-newer-direct']);

      // 2. 位于第 2 页时忙态先排队 reload 再排队 query，reload 重置第 1 页语义不得被降级
      const busyPage2 = createDeferred<{
        items: { id: string }[];
        total: number;
      }>();
      const [Grid2, gridApi2] = useVbenVxeGrid<{ id: string }>({
        gridOptions: {
          columns: [{ field: 'id', title: '编号' }],
          height: 240,
          pagerConfig: { pageSize: 10 },
          proxyConfig: {
            ajax: {
              query: async ({ page }, customValues) => {
                const tag = String(customValues.tag ?? 'default');
                calls.push({ page: page.currentPage, tag });
                if (tag === 'busy-p2') return busyPage2.promise;
                return { items: [{ id: `r-${tag}` }], total: 50 };
              },
            },
            autoLoad: false,
          },
          rowConfig: { keyField: 'id' },
        },
      });
      const app2 = createApp({ render: () => h(Grid2) });
      app2.use(createPinia());
      await setupI18n(app2);
      const host2 = document.createElement('div');
      document.body.append(host2);
      app2.mount(host2);
      onTestFinished(() => {
        app2.unmount();
        host2.remove();
      });
      await nextTick();
      await nextTick();

      calls.length = 0;
      await withTimeout(gridApi2.query({ tag: 'init' }), 'grid2 init');
      await gridApi2.grid.setCurrentPage(2);
      const pBusy = gridApi2.query({ tag: 'busy-p2' });
      await vi.waitFor(
        () => expect(calls.at(-1)).toEqual({ page: 2, tag: 'busy-p2' }),
        { timeout: WAIT_TIMEOUT },
      );

      const pReload = gridApi2.reload({ tag: 'search-reload' });
      const pFollowQuery = gridApi2.query({ tag: 'follow-query' });
      busyPage2.resolve({ items: [{ id: 'p2' }], total: 50 });
      const [busyResult, reloadResult, followResult] = await withTimeout(
        Promise.all([pBusy, pReload, pFollowQuery]),
        'flush merged reload+query',
      );
      expect(busyResult).toMatchObject({ outcome: 'stale', status: false });
      expect(reloadResult).toMatchObject({ outcome: 'stale', status: false });
      expect(followResult).toMatchObject({
        outcome: 'succeeded',
        status: true,
      });
      expect(calls.at(-1)?.page).toBe(1);
    },
    TEST_TIMEOUT,
  );

  it(
    '翻页请求失败时恢复上次成功页码，忙态切页保留最后页码',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      await initComponentAdapter();
      await initSetupVbenForm();

      const pagesRequested: number[] = [];
      const page2Deferred = createDeferred<{
        items: { id: string }[];
        total: number;
      }>();
      const page3Deferred = createDeferred<{
        items: { id: string }[];
        total: number;
      }>();
      const page4Deferred = createDeferred<{
        items: { id: string }[];
        total: number;
      }>();

      const [Grid, gridApi] = useVbenVxeGrid<{ id: string }>({
        gridOptions: {
          columns: [{ field: 'id', title: '编号' }],
          height: 300,
          pagerConfig: { pageSize: 10 },
          proxyConfig: {
            ajax: {
              query: async ({ page }) => {
                pagesRequested.push(page.currentPage);
                if (page.currentPage === 1) {
                  return { items: [{ id: 'p1-1' }], total: 50 };
                }
                if (page.currentPage === 2) return page2Deferred.promise;
                if (page.currentPage === 3) return page3Deferred.promise;
                return page4Deferred.promise;
              },
            },
            autoLoad: false,
          },
          rowConfig: { keyField: 'id' },
        },
      });

      const app = createApp({ render: () => h(Grid) });
      app.use(createPinia());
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

      await withTimeout(gridApi.query(), 'initial page 1');
      expect(gridApi.grid.getCurrentPage()).toBe(1);
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['p1-1']);

      // 点击第 2 页后在途又切到第 3 页：第 2 页晚到不发布，自动补发第 3 页
      const pagerBtn = (pageNum: string) =>
        [...host.querySelectorAll<HTMLElement>('.vxe-pager--num-btn')].find(
          (btn) => btn.textContent?.trim() === pageNum,
        )!;

      pagerBtn('2').click();
      await vi.waitFor(() => expect(pagesRequested).toEqual([1, 2]), {
        timeout: WAIT_TIMEOUT,
      });
      pagerBtn('3').click();

      page2Deferred.resolve({ items: [{ id: 'p2-stale' }], total: 50 });
      await vi.waitFor(() => expect(pagesRequested).toEqual([1, 2, 3]), {
        timeout: WAIT_TIMEOUT,
      });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['p1-1']);

      page3Deferred.resolve({ items: [{ id: 'p3-fresh' }], total: 50 });
      await vi.waitFor(
        () => {
          expect(
            gridApi.grid.getTableData().fullData.map((row) => row.id),
          ).toEqual(['p3-fresh']);
          expect(gridApi.grid.getCurrentPage()).toBe(3);
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 第 4 页失败：页码回退到第 3 页，行保持第 3 页
      pagerBtn('4').click();
      await vi.waitFor(() => expect(pagesRequested).toEqual([1, 2, 3, 4]), {
        timeout: WAIT_TIMEOUT,
      });
      page4Deferred.reject(new Error('网络错误'));
      await vi.waitFor(() => expect(gridApi.grid.getCurrentPage()).toBe(3), {
        timeout: WAIT_TIMEOUT,
      });
      expect(
        gridApi.grid.getTableData().fullData.map((row) => row.id),
      ).toEqual(['p3-fresh']);
    },
    TEST_TIMEOUT,
  );

  it(
    '字典数据从表在途连续切换主项时保留最后类型、拦截忙态导出、前次失败后自动补发并在就绪后允许导出',
    async () => {
      const warnSpy = vi
        .spyOn(ElMessage, 'warning')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => {
        warnSpy.mockRestore();
        errorSpy.mockRestore();
      });

      await initComponentAdapter();
      await initSetupVbenForm();

      const reqA = createDeferred<{ items: any[]; total: number }>();
      const reqB = createDeferred<{ items: any[]; total: number }>();
      const reqD = createDeferred<{ items: any[]; total: number }>();
      mocks.getDictDataPage.mockImplementation(async (params: any) => {
        if (params.dictType === 'type_a') return reqA.promise;
        if (params.dictType === 'type_b') return reqB.promise;
        if (params.dictType === 'type_d') return reqD.promise;
        return { items: [], total: 0 };
      });

      const dictType = ref('type_a');
      const pinia = createPinia();
      useAccessStore(pinia).setAccessCodes(['system:dict:export']);
      const app = createApp({
        render: () => h(DictDataGrid, { dictType: dictType.value }),
      });
      app.use(pinia);
      await setupI18n(app);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      onTestFinished(() => {
        app.unmount();
        host.remove();
      });

      await vi.waitFor(
        () =>
          expect(mocks.getDictDataPage).toHaveBeenCalledWith(
            expect.objectContaining({ dictType: 'type_a' }),
          ),
        { timeout: WAIT_TIMEOUT },
      );

      // type_a 在途时连切 type_c -> type_b
      dictType.value = 'type_c';
      await nextTick();
      dictType.value = 'type_b';
      await nextTick();

      // 在途切换期间点击导出应被拦截
      const exportButton = [...host.querySelectorAll('button')].find((btn) =>
        /(导出|Export)/i.test(btn.textContent?.trim() ?? ''),
      )!;
      exportButton.click();
      await nextTick();
      expect(warnSpy).toHaveBeenCalled();
      expect(mocks.getExportDictDataFields).not.toHaveBeenCalled();

      // type_a 失败，系统自动补发最终目标 type_b（跳过 type_c）
      reqA.reject(new Error('type_a timeout'));
      await vi.waitFor(
        () =>
          expect(mocks.getDictDataPage).toHaveBeenCalledWith(
            expect.objectContaining({ dictType: 'type_b', page: 1 }),
          ),
        { timeout: WAIT_TIMEOUT },
      );
      expect(
        mocks.getDictDataPage.mock.calls.map((call) => call[0].dictType),
      ).toEqual(['type_a', 'type_b']);

      reqB.resolve({
        items: [
          {
            dictType: 'type_b',
            id: 'b-1',
            label: '乙标签',
            status: 0,
            value: 'b1',
          },
        ],
        total: 1,
      });
      await vi.waitFor(() => expect(host.textContent).toContain('乙标签'), {
        timeout: WAIT_TIMEOUT,
      });

      // 切到 type_d 在途时，type_b 不会再被覆盖；待 type_d 完成后展示 type_d 且统一忙态释放允许导出
      dictType.value = 'type_d';
      await nextTick();
      await vi.waitFor(
        () =>
          expect(mocks.getDictDataPage).toHaveBeenCalledWith(
            expect.objectContaining({ dictType: 'type_d', page: 1 }),
          ),
        { timeout: WAIT_TIMEOUT },
      );
      reqD.resolve({
        items: [
          {
            dictType: 'type_d',
            id: 'd-1',
            label: '丁标签',
            status: 0,
            value: 'd1',
          },
        ],
        total: 1,
      });
      await vi.waitFor(() => expect(host.textContent).toContain('丁标签'), {
        timeout: WAIT_TIMEOUT,
      });
      expect(host.textContent).not.toContain('乙标签');

      warnSpy.mockClear();
      exportButton.click();
      await vi.waitFor(
        () => expect(mocks.getExportDictDataFields).toHaveBeenCalledTimes(1),
        { timeout: WAIT_TIMEOUT },
      );
      expect(warnSpy).not.toHaveBeenCalled();
    },
    TEST_TIMEOUT,
  );

  it(
    '配置数据从表在途连续切换配置类型时保留最后类型、阻断过期导出并在就绪后允许导出',
    async () => {
      const warnSpy = vi
        .spyOn(ElMessage, 'warning')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => warnSpy.mockRestore());

      await initComponentAdapter();
      await initSetupVbenForm();

      const req1 = createDeferred<{ items: any[]; total: number }>();
      const req3 = createDeferred<{ items: any[]; total: number }>();
      mocks.getConfigDataPage.mockImplementation(async (params: any) => {
        if (params.typeId === '100') return req1.promise;
        if (params.typeId === '300') return req3.promise;
        return { items: [], total: 0 };
      });

      const typeId = ref<string | undefined>('100');
      const pinia = createPinia();
      useAccessStore(pinia).setAccessCodes(['infra:config:export']);
      const app = createApp({
        render: () => h(ConfigDataGrid, { typeId: typeId.value }),
      });
      app.use(pinia);
      await setupI18n(app);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      onTestFinished(() => {
        app.unmount();
        host.remove();
      });

      await vi.waitFor(
        () =>
          expect(mocks.getConfigDataPage).toHaveBeenCalledWith(
            expect.objectContaining({ typeId: '100' }),
          ),
        { timeout: WAIT_TIMEOUT },
      );

      // 100 在途时连切 200 -> 300
      typeId.value = '200';
      await nextTick();
      typeId.value = '300';
      await nextTick();

      // 在途时禁止导出
      const exportButton = [...host.querySelectorAll('button')].find((btn) =>
        /(导出|Export)/i.test(btn.textContent?.trim() ?? ''),
      )!;
      exportButton.click();
      await nextTick();
      expect(warnSpy).toHaveBeenCalled();
      expect(mocks.getExportConfigDataFields).not.toHaveBeenCalled();

      // 100 晚到返回，不发布 100 的行，自动补发 300
      req1.resolve({
        items: [
          { id: 'cfg-1', key: 'old.key', name: '旧配置100', typeId: '100' },
        ],
        total: 1,
      });
      await vi.waitFor(
        () =>
          expect(mocks.getConfigDataPage).toHaveBeenCalledWith(
            expect.objectContaining({ page: 1, typeId: '300' }),
          ),
        { timeout: WAIT_TIMEOUT },
      );
      expect(host.textContent).not.toContain('旧配置100');
      expect(
        mocks.getConfigDataPage.mock.calls.map((call) => call[0].typeId),
      ).toEqual(['100', '300']);

      req3.resolve({
        items: [
          { id: 'cfg-3', key: 'new.key', name: '新配置300', typeId: '300' },
        ],
        total: 1,
      });
      await vi.waitFor(() => expect(host.textContent).toContain('新配置300'), {
        timeout: WAIT_TIMEOUT,
      });
      expect(host.textContent).not.toContain('旧配置100');

      warnSpy.mockClear();
      exportButton.click();
      await vi.waitFor(
        () => expect(mocks.getExportConfigDataFields).toHaveBeenCalledTimes(1),
        { timeout: WAIT_TIMEOUT },
      );
      expect(warnSpy).not.toHaveBeenCalled();
    },
    TEST_TIMEOUT,
  );

  async function expectReselectAfterFailedPageAndMasterSwitch(options: {
    authCode: string;
    deleteBatch: typeof mocks.deleteDictDataList;
    loadPage: typeof mocks.getDictDataPage;
    masterKey: 'dictType' | 'typeId';
    masterValues: [string, string];
    mountGrid: (master: { value: string }) => ReturnType<typeof h>;
    rowLabels: [string, string];
  }) {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as any);
    const successSpy = vi
      .spyOn(ElMessage, 'success')
      .mockImplementation(() => ({ close: vi.fn() }) as any);
    onTestFinished(() => {
      errorSpy.mockRestore();
      successSpy.mockRestore();
    });

    await initComponentAdapter();
    await initSetupVbenForm();

    const [masterA, masterB] = options.masterValues;
    const [labelA, labelB] = options.rowLabels;
    const reqB = createDeferred<{ items: any[]; total: number }>();
    options.loadPage.mockImplementation(async (params: any) => {
      if (params[options.masterKey] === masterB) return reqB.promise;
      if (params.page === 2) throw new Error('第 2 页加载失败');
      return {
        items: [{ id: 'row-a-1', label: labelA, name: labelA, status: 0 }],
        total: 25,
      };
    });
    options.deleteBatch.mockResolvedValue(true);

    const master = ref(masterA);
    const pinia = createPinia();
    useAccessStore(pinia).setAccessCodes([options.authCode]);
    const app = createApp({ render: () => options.mountGrid(master) });
    app.use(pinia);
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    await vi.waitFor(() => expect(host.textContent).toContain(labelA), {
      timeout: WAIT_TIMEOUT,
    });

    // 批量删除按钮按中文文案或翻译键匹配，与当前加载的语言包无关
    const batchDeleteButton = () =>
      [...host.querySelectorAll<HTMLButtonElement>('button')].find((btn) =>
        /批量删除|deleteBatch/.test(btn.textContent ?? ''),
      )!;
    const lastRowCheckbox = () =>
      [...host.querySelectorAll<HTMLElement>('.vxe-cell--checkbox')].at(-1)!;
    expect(batchDeleteButton(), host.textContent ?? '').toBeTruthy();
    expect(batchDeleteButton().disabled).toBe(true);

    // 同主项第 1 页加载完成后勾选，批量删除可用
    lastRowCheckbox().click();
    await vi.waitFor(() => expect(batchDeleteButton().disabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    lastRowCheckbox().click();
    await vi.waitFor(() => expect(batchDeleteButton().disabled).toBe(true), {
      timeout: WAIT_TIMEOUT,
    });

    // 翻第 2 页失败：表格保留第 1 页旧行并回退到第 1 页
    [...host.querySelectorAll<HTMLElement>('.vxe-pager--num-btn')]
      .find((btn) => btn.textContent?.trim() === '2')!
      .click();
    await vi.waitFor(
      () => {
        expect(options.loadPage).toHaveBeenCalledWith(
          expect.objectContaining({ page: 2 }),
        );
        expect(errorSpy).toHaveBeenCalledTimes(1);
      },
      { timeout: WAIT_TIMEOUT },
    );
    await nextTick();
    expect(host.textContent).toContain(labelA);

    // 仍展示的旧行可以重新勾选，批量删除可用并提交该行
    lastRowCheckbox().click();
    await vi.waitFor(() => expect(batchDeleteButton().disabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    batchDeleteButton().click();
    const confirmButton = await vi.waitFor(
      () => {
        const button = document.querySelector<HTMLButtonElement>(
          '.el-popconfirm__action .el-button--primary',
        );
        expect(button).not.toBeNull();
        return button!;
      },
      { timeout: WAIT_TIMEOUT },
    );
    confirmButton.click();
    await vi.waitFor(
      () =>
        expect(options.deleteBatch).toHaveBeenCalledWith(['row-a-1'], {
          __session: signedInSession,
        }),
      { timeout: WAIT_TIMEOUT },
    );
    await vi.waitFor(
      () =>
        expect(options.loadPage).toHaveBeenLastCalledWith(
          expect.objectContaining({ [options.masterKey]: masterA, page: 1 }),
        ),
      { timeout: WAIT_TIMEOUT },
    );
    await vi.waitFor(() => expect(batchDeleteButton().disabled).toBe(true), {
      timeout: WAIT_TIMEOUT,
    });

    // 切主项在途：旧主项的行即使还显示也不能勾选进批量删除
    master.value = masterB;
    await nextTick();
    await vi.waitFor(
      () =>
        expect(options.loadPage).toHaveBeenCalledWith(
          expect.objectContaining({ [options.masterKey]: masterB }),
        ),
      { timeout: WAIT_TIMEOUT },
    );
    expect(host.textContent).toContain(labelA);
    lastRowCheckbox().click();
    await nextTick();
    await nextTick();
    expect(batchDeleteButton().disabled).toBe(true);

    // 新主项加载完成后，新行可以勾选
    reqB.resolve({
      items: [{ id: 'row-b-1', label: labelB, name: labelB, status: 0 }],
      total: 1,
    });
    await vi.waitFor(() => expect(host.textContent).toContain(labelB), {
      timeout: WAIT_TIMEOUT,
    });
    expect(host.textContent).not.toContain(labelA);
    lastRowCheckbox().click();
    await vi.waitFor(() => expect(batchDeleteButton().disabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
  }

  it(
    '字典数据从表翻页失败保留旧行后仍可勾选批量删除，切换字典类型在途时旧行不可勾选',
    async () => {
      await expectReselectAfterFailedPageAndMasterSwitch({
        authCode: 'system:dict:delete',
        deleteBatch: mocks.deleteDictDataList,
        loadPage: mocks.getDictDataPage,
        masterKey: 'dictType',
        masterValues: ['type_a', 'type_b'],
        mountGrid: (master) => h(DictDataGrid, { dictType: master.value }),
        rowLabels: ['甲类第一行', '乙类第一行'],
      });
    },
    TEST_TIMEOUT,
  );

  it(
    '配置数据从表翻页失败保留旧行后仍可勾选批量删除，切换配置类型在途时旧行不可勾选',
    async () => {
      await expectReselectAfterFailedPageAndMasterSwitch({
        authCode: 'infra:config:delete',
        deleteBatch: mocks.deleteConfigDataList,
        loadPage: mocks.getConfigDataPage,
        masterKey: 'typeId',
        masterValues: ['100', '200'],
        mountGrid: (master) => h(ConfigDataGrid, { typeId: master.value }),
        rowLabels: ['配置一百', '配置二百'],
      });
    },
    TEST_TIMEOUT,
  );
});
