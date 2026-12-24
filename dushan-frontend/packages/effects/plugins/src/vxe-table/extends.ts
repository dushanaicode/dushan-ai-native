import type { VxeGridProps, VxeUIExport } from 'vxe-table';

import type { Recordable } from '@vben/types';

import type { ProxyRequestResult, VxeGridApi } from './api';

import { formatDate, formatDateTime, isFunction } from '@vben/utils';

import { StaleProxyQueryError } from './api';

export function extendProxyOptions(
  api: VxeGridApi,
  options: VxeGridProps,
  getFormValues: () => Recordable<any>,
) {
  const ajax = options.proxyConfig
    ? (options.proxyConfig.ajax as Recordable<any> | undefined)
    : undefined;
  if (ajax && isFunction(ajax.query)) {
    const rawQuery = ajax.query;
    const rawQuerySuccess = isFunction(ajax.querySuccess)
      ? ajax.querySuccess
      : undefined;
    const rawQueryError = isFunction(ajax.queryError)
      ? ajax.queryError
      : undefined;

    const mergeCustomValues = (customValues: Recordable<any>) => ({
      /**
       * 开启toolbarConfig.refresh功能
       * 点击刷新按钮 这里的值为PointerEvent 会携带错误参数
       */
      ...(customValues instanceof PointerEvent ? {} : customValues),
      ...getFormValues(),
    });

    api.setState({
      gridOptions: {
        proxyConfig: {
          ajax: {
            query: async (
              params: Recordable<any>,
              customValues: Recordable<any>,
              ...args: Recordable<any>[]
            ) => {
              const seq = api.beginProxyQuery();
              try {
                const data = await rawQuery(
                  params,
                  mergeCustomValues(customValues),
                  ...args,
                );
                if (api.isStaleProxyQuery(seq)) {
                  throw new StaleProxyQueryError();
                }
                return data;
              } catch (error) {
                if (api.isStaleProxyQuery(seq)) {
                  throw new StaleProxyQueryError();
                }
                throw error;
              }
            },
            querySuccess: (
              params: Recordable<any>,
              customValues: Recordable<any>,
              ...args: Recordable<any>[]
            ) => {
              const pageInfo =
                params.page && typeof params.page === 'object'
                  ? (params.page as Recordable<any>)
                  : undefined;
              const requeued = api.tryQueueOutOfRangeRequery(
                pageInfo ? pageInfo.currentPage : undefined,
                pageInfo ? pageInfo.pageSize : undefined,
                params.response,
              );
              const isStale = requeued || api.isActiveQueryStale();
              if (!isStale) {
                api.recordCommittedPage();
              }
              const result: ProxyRequestResult = isStale
                ? { outcome: 'stale', status: false }
                : { outcome: 'succeeded', status: true };
              if (!rawQuerySuccess) {
                api.endProxyQuery(result);
                return;
              }
              // VXE 不等待钩子。让当前请求单独等待它，避免阻塞钩子触发的新查询。
              const hook = Promise.resolve().then(() =>
                rawQuerySuccess(
                  params,
                  mergeCustomValues(customValues),
                  ...args,
                ),
              );
              api.endProxyQuery(
                hook.then(
                  () => result,
                  (error): ProxyRequestResult =>
                    isStale
                      ? result
                      : { error, outcome: 'failed', status: false },
                ),
              );
              return hook;
            },
            queryError: async (
              params: Recordable<any>,
              customValues: Recordable<any>,
              ...args: Recordable<any>[]
            ) => {
              const isStale =
                params.response instanceof StaleProxyQueryError ||
                api.isActiveQueryStale();
              if (!isStale && !api.hasPendingProxyRequest()) {
                api.restoreLastCommittedPage();
              } else {
                api.clearOutOfRangeRequeryGuard();
              }
              api.endProxyQuery(
                isStale
                  ? { outcome: 'stale', status: false }
                  : {
                      error: params.response,
                      outcome: 'failed',
                      status: false,
                    },
              );
              if (rawQueryError) {
                return await rawQueryError(
                  params,
                  mergeCustomValues(customValues),
                  ...args,
                );
              }
            },
          },
        },
      },
    });
  }

  ['queryAll', 'queryAllSuccess', 'queryAllError'].forEach((key) => {
    extendProxyOption(key, api, options, getFormValues);
  });
}

function extendProxyOption(
  key: string,
  api: VxeGridApi,
  options: VxeGridProps,
  getFormValues: () => Recordable<any>,
) {
  const { proxyConfig } = options;
  const configFn = (proxyConfig?.ajax as Recordable<any>)?.[key];
  if (!isFunction(configFn)) {
    return options;
  }

  const wrapperFn = async (
    params: Recordable<any>,
    customValues: Recordable<any>,
    ...args: Recordable<any>[]
  ) => {
    const formValues = getFormValues();
    const data = await configFn(
      params,
      {
        /**
         * 开启toolbarConfig.refresh功能
         * 点击刷新按钮 这里的值为PointerEvent 会携带错误参数
         */
        ...(customValues instanceof PointerEvent ? {} : customValues),
        ...formValues,
      },
      ...args,
    );
    return data;
  };
  api.setState({
    gridOptions: {
      proxyConfig: {
        ajax: {
          [key]: wrapperFn,
        },
      },
    },
  });
}

export function extendsDefaultFormatter(vxeUI: VxeUIExport) {
  vxeUI.formats.add('formatDate', {
    tableCellFormatMethod({ cellValue }) {
      return formatDate(cellValue);
    },
  });

  vxeUI.formats.add('formatDateTime', {
    tableCellFormatMethod({ cellValue }) {
      return formatDateTime(cellValue);
    },
  });
}
