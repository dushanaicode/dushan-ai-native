import type { FormValues } from '@vben/common-ui';
import type { VxeTableGridOptions } from '@vben/plugins/vxe-table';

import type { ComponentPropsMap, ComponentType } from './component';

import { h } from 'vue';

import {
  setupVbenVxeTable,
  StaleProxyQueryError,
  useVbenVxeGrid as useGrid,
} from '@vben/plugins/vxe-table';

import { ElButton, ElImage } from 'element-plus';

import { notifyError } from '../api/error-feedback';
import { parseListResult, parsePageResult } from '../api/response';
import DictTag from '../components/dict-tag.vue';
import TagPreview from '../components/tag-preview.vue';
import CellSwitch from './cell-switch.vue';
import { useVbenForm } from './form';

setupVbenVxeTable({
  configVxeTable: (vxeUI) => {
    vxeUI.setConfig({
      grid: {
        align: 'center',
        border: false,
        columnConfig: {
          resizable: true,
        },
        minHeight: 180,
        formConfig: {
          // 全局禁用vxe-table的表单配置，使用formOptions
          enabled: false,
        },
        proxyConfig: {
          autoLoad: true,
          response: {
            result: ({ data }) => parsePageResult(data).items,
            total: ({ data }) => parsePageResult(data).total,
            list: ({ data }) => parseListResult(data),
          },
          showActiveMsg: true,
          showResponseMsg: false,
        },
        round: true,
        showOverflow: true,
        size: 'small',
      } as VxeTableGridOptions,
    });

    // 表格配置项可以用 cellRender: { name: 'CellImage' },
    vxeUI.renderer.add('CellImage', {
      renderTableDefault(renderOpts, params) {
        const { props } = renderOpts;
        const { column, row } = params;
        const src = row[column.field];
        return h(ElImage, { src, previewSrcList: [src], ...props });
      },
    });

    // 表格配置项可以用 cellRender: { name: 'CellLink' },
    vxeUI.renderer.add('CellLink', {
      renderTableDefault(renderOpts) {
        const { props } = renderOpts;
        return h(
          ElButton,
          { size: 'small', link: true },
          { default: () => props?.text },
        );
      },
    });

    vxeUI.renderer.add('CellSwitch', {
      renderTableDefault({ props }, { column, row }) {
        const { change, ...switchProps } = props as {
          auth: string[];
          change: (value: number, record: typeof row) => Promise<unknown>;
        };
        return h(CellSwitch, {
          ...switchProps,
          change: (value) => change(value, row),
          modelValue: row[column.field],
          'onUpdate:modelValue': (value) => {
            row[column.field] = value;
          },
        });
      },
    });

    vxeUI.renderer.add('CellTagStyle', {
      renderTableDefault(_options, { column, row }) {
        const tagStyle = row[column.field];
        return tagStyle === null || tagStyle === undefined
          ? ''
          : h(TagPreview, { tagStyle, text: row.label });
      },
    });
    vxeUI.renderer.add('CellDict', {
      renderTableDefault({ props }, { column, row }) {
        const options = props as { type: string };
        return h(DictTag, { ...options, value: row[column.field] });
      },
    });
  },
  useVbenForm,
});

interface ProxyQueryParamsLike {
  $grid?: {
    props?: {
      pagerConfig?: {
        enabled?: boolean;
      };
    };
  };
}

function wrapProxyOptions<
  T extends Record<string, any>,
  TFormValues extends FormValues,
  TSubmitValues extends FormValues,
>(
  options: Parameters<
    typeof useGrid<
      T,
      ComponentType,
      ComponentPropsMap,
      TFormValues,
      TSubmitValues
    >
  >[0],
) {
  const gridOptions = options.gridOptions;
  if (
    !gridOptions ||
    !gridOptions.proxyConfig ||
    !gridOptions.proxyConfig.ajax
  ) {
    return options;
  }
  const ajax = gridOptions.proxyConfig.ajax;
  if (typeof ajax.query !== 'function') {
    return options;
  }
  const rawQuery = ajax.query as (...callArgs: unknown[]) => unknown;
  const rawQueryError =
    typeof ajax.queryError === 'function'
      ? (ajax.queryError as (...callArgs: unknown[]) => unknown)
      : undefined;
  const defaultIsPaginated =
    !gridOptions.pagerConfig || gridOptions.pagerConfig.enabled !== false;

  return {
    ...options,
    gridOptions: {
      ...gridOptions,
      proxyConfig: {
        ...gridOptions.proxyConfig,
        ajax: {
          ...ajax,
          query: async (params: ProxyQueryParamsLike, ...args: unknown[]) => {
            const result = await rawQuery(params, ...args);
            const gridPagerConfig =
              params && params.$grid && params.$grid.props
                ? params.$grid.props.pagerConfig
                : undefined;
            const isPaginated =
              gridPagerConfig !== undefined
                ? gridPagerConfig.enabled !== false
                : defaultIsPaginated;
            return isPaginated
              ? parsePageResult(result)
              : parseListResult(result);
          },
          queryError: (params: { response?: unknown }, ...args: unknown[]) => {
            const error = params.response;
            if (!(error instanceof StaleProxyQueryError)) {
              notifyError(error);
            }
            if (rawQueryError) {
              return rawQueryError(params, ...args);
            }
          },
        },
      },
    },
  };
}

export const useVbenVxeGrid = <
  T extends Record<string, any>,
  TFormValues extends FormValues = FormValues,
  TSubmitValues extends FormValues = TFormValues,
>(
  options: Parameters<
    typeof useGrid<
      T,
      ComponentType,
      ComponentPropsMap,
      TFormValues,
      TSubmitValues
    >
  >[0],
) =>
  useGrid<T, ComponentType, ComponentPropsMap, TFormValues, TSubmitValues>(
    wrapProxyOptions(options),
  );

export { ACTION_ICON } from '../components/table-action/icons';
export { default as TableAction } from '../components/table-action/table-action.vue';

export { StaleProxyQueryError } from '@vben/plugins/vxe-table';
export type * from '@vben/plugins/vxe-table';
