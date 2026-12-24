import type { VxeGridInstance } from 'vxe-table';

import type {
  BaseFormComponentType,
  ExtendedFormApi,
  FormValues,
} from '@vben-core/form-ui';

import type { VxeGridProps } from './types';
import type { ViewedRowHelper } from './use-viewed-row';

import { toRaw } from 'vue';

import { Store } from '@vben-core/shared/store';
import {
  bindMethods,
  isBoolean,
  isFunction,
  mergeWithArrayOverride,
  StateHandler,
} from '@vben-core/shared/utils';

function getDefaultState(): VxeGridProps {
  return {
    class: '',
    gridClass: '',
    gridOptions: {},
    gridEvents: {},
    formOptions: undefined,
    showSearchForm: true,
  };
}

export class StaleProxyQueryError extends Error {
  constructor(message = '忽略已过期的表格查询响应') {
    super(message);
    this.name = 'StaleProxyQueryError';
  }
}

export type ProxyQueryOutcome = 'failed' | 'stale' | 'succeeded';

export interface ProxyRequestResult {
  error?: unknown;
  outcome: ProxyQueryOutcome;
  status: boolean;
}

function isProxyStatusTrue(value: unknown): boolean {
  return (
    typeof value === 'object' &&
    value !== null &&
    'status' in value &&
    (value as { status?: unknown }).status === true
  );
}

function isProxyStatusFalse(value: unknown): boolean {
  return (
    typeof value === 'object' &&
    value !== null &&
    'status' in value &&
    (value as { status?: unknown }).status === false
  );
}

interface ProxyDispatch {
  result: null | Promise<ProxyRequestResult> | ProxyRequestResult;
}

interface PendingProxyRequest {
  code: 'query' | 'reload';
  params?: Record<string, any>;
}

interface CommittedPageState {
  currentPage: number;
  pageSize: number;
}

export class VxeGridApi<
  T extends Record<string, any> = any,
  D extends BaseFormComponentType = BaseFormComponentType,
  P extends Record<string, any> = Record<never, never>,
  TFormValues extends FormValues = FormValues,
  TSubmitValues extends FormValues = TFormValues,
> {
  public formApi = {} as ExtendedFormApi<TFormValues, D, P, TSubmitValues>;

  // private prevState: null | VxeGridProps = null;
  public grid = {} as VxeGridInstance<T>;
  public state: null | VxeGridProps<T, D, P, TFormValues, TSubmitValues> = null;

  public store: Store<VxeGridProps<T, D, P, TFormValues, TSubmitValues>>;

  /**
   * 已读行 helper（在 mount 中初始化，业务能力全部封装在 useViewedRow 中）
   */
  public viewedRowHelper: null | ViewedRowHelper<T> = null;

  private activeDispatch: null | ProxyDispatch = null;

  private activeQuerySeq = 0;

  private clampedRequeryTarget: CommittedPageState | null = null;

  private dispatchingPendingFlush = false;

  private flushScheduled = false;

  private hasStartedQuery = false;

  private isMounted = false;

  private lastCommittedPage: CommittedPageState | null = null;

  private latestQuerySeq = 0;

  private pendingProxyRequest: null | PendingProxyRequest = null;

  private pendingWaiters: Array<(result: ProxyRequestResult) => void> = [];

  private proxyQueryInFlight = false;

  private stateHandler: StateHandler;

  constructor(
    options: VxeGridProps<
      T,
      D,
      P,
      TFormValues,
      TSubmitValues
    > = {} as VxeGridProps<T, D, P, TFormValues, TSubmitValues>,
  ) {
    const storeState = { ...options };

    const defaultState = getDefaultState();
    this.store = new Store<VxeGridProps<T, D, P, TFormValues, TSubmitValues>>(
      mergeWithArrayOverride(storeState, defaultState) as VxeGridProps<
        T,
        D,
        P,
        TFormValues,
        TSubmitValues
      >,
    );

    this.store.subscribe((state) => {
      // this.prevState = this.state;
      this.state = state;
    });

    this.state = this.store.state;
    this.stateHandler = new StateHandler();
    bindMethods(this);
  }

  /**
   * 清除所有已读状态
   */
  clearViewedRows() {
    this.viewedRowHelper?.clearViewed();
  }

  /**
   * 获取所有已读的 key 集合（返回副本，避免外部修改内部状态）
   */
  getViewedKeys(): Set<number | string> {
    const raw = this.viewedRowHelper?.viewedSet.value;
    return raw ? new Set(raw) : new Set();
  }

  /**
   * 判断某行是否已读
   */
  isRowViewed(record: T): boolean {
    return this.viewedRowHelper?.isViewed(record) ?? false;
  }

  /**
   * 批量标记行为已读
   */
  markKeysAsViewed(keys: Array<number | string>) {
    this.viewedRowHelper?.markKeysAsViewed(keys);
  }

  /**
   * 标记某行为已读
   */
  markRowAsViewed(record: T) {
    this.viewedRowHelper?.markAsViewed(record);
  }

  beginProxyQuery(): number {
    const fromPendingFlush = this.dispatchingPendingFlush;
    this.dispatchingPendingFlush = false;
    if (!fromPendingFlush) {
      this.clampedRequeryTarget = null;
      this.pendingProxyRequest = null;
      this.resolvePendingWaiters({ outcome: 'stale', status: false });
    }
    this.hasStartedQuery = true;
    this.proxyQueryInFlight = true;
    this.latestQuerySeq += 1;
    this.activeQuerySeq = this.latestQuerySeq;
    return this.latestQuerySeq;
  }

  clearOutOfRangeRequeryGuard() {
    this.clampedRequeryTarget = null;
  }

  endProxyQuery(result?: Promise<ProxyRequestResult> | ProxyRequestResult) {
    if (this.activeDispatch !== null && result !== undefined) {
      this.activeDispatch.result = result;
      this.activeDispatch = null;
    }
    this.proxyQueryInFlight = false;
    if (this.pendingProxyRequest !== null && !this.flushScheduled) {
      this.flushScheduled = true;
      queueMicrotask(() => {
        void this.flushPendingProxyRequest();
      });
    }
  }

  hasPendingProxyRequest(): boolean {
    return this.pendingProxyRequest !== null || this.flushScheduled;
  }

  hasStartedProxyQuery(): boolean {
    return this.hasStartedQuery;
  }

  isActiveQueryStale(): boolean {
    return this.activeQuerySeq !== this.latestQuerySeq;
  }

  isMountedState(): boolean {
    return this.isMounted;
  }

  isQueryBusy(): boolean {
    return (
      this.proxyQueryInFlight ||
      this.flushScheduled ||
      this.pendingProxyRequest !== null
    );
  }

  isQueryInFlight(): boolean {
    return this.proxyQueryInFlight;
  }

  isStaleProxyQuery(seq: number): boolean {
    return seq !== this.latestQuerySeq;
  }

  mount(
    instance: null | VxeGridInstance,
    formApi: ExtendedFormApi<TFormValues, D, P, TSubmitValues>,
  ) {
    if (!this.isMounted && instance) {
      this.grid = instance;
      this.formApi = formApi;
      this.stateHandler.setConditionTrue();
      this.isMounted = true;
    }
  }

  async query(params: Record<string, any> = {}): Promise<ProxyRequestResult> {
    return this.enqueueProxyRequest('query', toRaw(params));
  }

  queuePendingPageQuery() {
    this.clampedRequeryTarget = null;
    this.latestQuerySeq += 1;
    this.pendingProxyRequest = { code: 'query' };
    this.resolvePendingWaiters({ outcome: 'stale', status: false });
  }

  recordCommittedPage() {
    this.clampedRequeryTarget = null;
    if (
      typeof this.grid.getCurrentPage === 'function' &&
      typeof this.grid.getPageSize === 'function'
    ) {
      this.lastCommittedPage = {
        currentPage: this.grid.getCurrentPage(),
        pageSize: this.grid.getPageSize(),
      };
    }
  }

  async reload(params: Record<string, any> = {}): Promise<ProxyRequestResult> {
    return this.enqueueProxyRequest('reload', toRaw(params));
  }

  restoreLastCommittedPage() {
    this.clampedRequeryTarget = null;
    if (!this.lastCommittedPage) {
      return;
    }
    if (typeof this.grid.setPageSize === 'function') {
      this.grid.setPageSize(this.lastCommittedPage.pageSize);
    }
    if (typeof this.grid.setCurrentPage === 'function') {
      this.grid.setCurrentPage(this.lastCommittedPage.currentPage);
    }
  }

  tryQueueOutOfRangeRequery(
    requestedPage: unknown,
    pageSize: unknown,
    response: unknown,
  ): boolean {
    if (
      typeof requestedPage !== 'number' ||
      !Number.isInteger(requestedPage) ||
      requestedPage <= 1 ||
      typeof pageSize !== 'number' ||
      !Number.isInteger(pageSize) ||
      pageSize <= 0 ||
      typeof response !== 'object' ||
      response === null ||
      Array.isArray(response)
    ) {
      this.clampedRequeryTarget = null;
      return false;
    }
    const body = response as Record<string, unknown>;
    if (
      !Array.isArray(body.items) ||
      body.items.length > 0 ||
      typeof body.total !== 'number' ||
      !Number.isSafeInteger(body.total) ||
      body.total <= 0
    ) {
      this.clampedRequeryTarget = null;
      return false;
    }
    const pageCount = Math.max(Math.ceil(body.total / pageSize), 1);
    if (requestedPage <= pageCount || this.hasPendingProxyRequest()) {
      this.clampedRequeryTarget = null;
      return false;
    }
    if (
      this.clampedRequeryTarget !== null &&
      this.clampedRequeryTarget.currentPage === pageCount &&
      this.clampedRequeryTarget.pageSize === pageSize
    ) {
      this.clampedRequeryTarget = null;
      return false;
    }
    this.clampedRequeryTarget = { currentPage: pageCount, pageSize };
    if (typeof this.grid.setCurrentPage === 'function') {
      this.grid.setCurrentPage(pageCount);
    }
    this.pendingProxyRequest = { code: 'query' };
    return true;
  }

  /**
   * 移除指定 key 的已读状态
   */
  removeViewedKeys(keys: Array<number | string>) {
    this.viewedRowHelper?.removeKeys(keys);
  }

  setGridOptions(
    options: Partial<
      VxeGridProps<T, D, P, TFormValues, TSubmitValues>['gridOptions']
    >,
  ) {
    this.setState({
      gridOptions: options,
    });
  }

  setLoading(isLoading: boolean) {
    this.setState({
      gridOptions: {
        loading: isLoading,
      },
    });
  }

  setState(
    stateOrFn:
      | ((
          prev: VxeGridProps<T, D, P, TFormValues, TSubmitValues>,
        ) => Partial<VxeGridProps<T, D, P, TFormValues, TSubmitValues>>)
      | Partial<VxeGridProps<T, D, P, TFormValues, TSubmitValues>>,
  ) {
    if (isFunction(stateOrFn)) {
      this.store.setState((prev) => {
        return mergeWithArrayOverride(stateOrFn(prev), prev);
      });
    } else {
      this.store.setState((prev) => mergeWithArrayOverride(stateOrFn, prev));
    }
  }

  toggleSearchForm(show?: boolean) {
    this.setState({
      showSearchForm: isBoolean(show) ? show : !this.state?.showSearchForm,
    });
    // nextTick(() => {
    //   this.grid.recalculate();
    // });
    return this.state?.showSearchForm;
  }

  unmount() {
    this.isMounted = false;
    this.hasStartedQuery = false;
    this.proxyQueryInFlight = false;
    this.dispatchingPendingFlush = false;
    this.flushScheduled = false;
    this.activeDispatch = null;
    this.activeQuerySeq = 0;
    this.latestQuerySeq += 1;
    this.clampedRequeryTarget = null;
    this.pendingProxyRequest = null;
    this.lastCommittedPage = null;
    this.resolvePendingWaiters({ outcome: 'stale', status: false });
    this.stateHandler.reset();
    this.viewedRowHelper = null;
  }

  private async dispatchProxyRequest(
    code: 'query' | 'reload',
    params?: Record<string, any>,
  ): Promise<ProxyRequestResult> {
    if (typeof this.grid.commitProxy !== 'function') {
      return {
        error: new Error('表格尚未挂载，无法执行代理查询'),
        outcome: 'failed',
        status: false,
      };
    }
    const dispatch: ProxyDispatch = { result: null };
    this.activeDispatch = dispatch;
    try {
      const rawResult =
        params === undefined
          ? await this.grid.commitProxy(code)
          : await this.grid.commitProxy(code, toRaw(params));
      if (dispatch.result !== null) {
        const result = await dispatch.result;
        if (result.outcome === 'succeeded' && isProxyStatusFalse(rawResult)) {
          return { outcome: 'failed', status: false };
        }
        return result;
      }
      if (isProxyStatusTrue(rawResult)) {
        return { outcome: 'succeeded', status: true };
      }
      return { outcome: 'failed', status: false };
    } catch (error) {
      if (dispatch.result !== null) {
        const result = await dispatch.result;
        if (result.outcome !== 'succeeded') return result;
      }
      const failureResult: ProxyRequestResult =
        error instanceof StaleProxyQueryError
          ? { outcome: 'stale', status: false }
          : { error, outcome: 'failed', status: false };
      if (this.activeDispatch === dispatch && this.proxyQueryInFlight) {
        this.endProxyQuery(failureResult);
      }
      return failureResult;
    } finally {
      if (this.activeDispatch === dispatch) {
        this.activeDispatch = null;
      }
    }
  }

  private enqueueProxyRequest(
    code: 'query' | 'reload',
    params?: Record<string, any>,
  ): Promise<ProxyRequestResult> {
    if (this.proxyQueryInFlight || this.flushScheduled) {
      this.clampedRequeryTarget = null;
      this.latestQuerySeq += 1;
      this.resolvePendingWaiters({ outcome: 'stale', status: false });
      const preserveReload =
        this.pendingProxyRequest !== null &&
        this.pendingProxyRequest.code === 'reload';
      this.pendingProxyRequest = {
        code: preserveReload ? 'reload' : code,
        params: params === undefined ? undefined : toRaw(params),
      };
      return new Promise<ProxyRequestResult>((resolve) => {
        this.pendingWaiters.push(resolve);
      });
    }
    return this.dispatchProxyRequest(code, params);
  }

  private async flushPendingProxyRequest() {
    this.flushScheduled = false;
    if (this.proxyQueryInFlight) {
      return;
    }
    const nextRequest = this.pendingProxyRequest;
    this.pendingProxyRequest = null;
    const waiters = this.pendingWaiters.splice(0);
    if (!nextRequest) {
      for (const resolve of waiters) {
        resolve({ outcome: 'stale', status: false });
      }
      return;
    }
    if (typeof this.grid.commitProxy !== 'function') {
      const failureResult: ProxyRequestResult = {
        error: new Error('表格尚未挂载，无法执行代理查询'),
        outcome: 'failed',
        status: false,
      };
      for (const resolve of waiters) {
        resolve(failureResult);
      }
      return;
    }
    this.dispatchingPendingFlush = true;
    let result: ProxyRequestResult = { outcome: 'failed', status: false };
    try {
      result = await this.dispatchProxyRequest(
        nextRequest.code,
        nextRequest.params,
      );
    } finally {
      this.dispatchingPendingFlush = false;
      for (const resolve of waiters) {
        resolve(result);
      }
    }
  }

  private resolvePendingWaiters(result: ProxyRequestResult) {
    for (const resolve of this.pendingWaiters.splice(0)) {
      resolve(result);
    }
  }
}
