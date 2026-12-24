import type { Version } from '../types';

import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';
export interface PropertyEdit {
  name: string;
  values: { id: null | string; name: string }[];
}
export interface Property extends Version {
  name: string;
  values: { id: string; name: string }[];
}
export interface PropertyQuery extends PageParam {
  name?: string;
}
export async function getPropertyPage(
  params: PropertyQuery,
  config: NativeRequestConfig,
) {
  return parsePageResult<Property>(
    await requestClient.get<PageResult<Property>>('/product/property/page', {
      ...config,
      params,
    }),
  );
}

export function createProperty(
  data: PropertyEdit,
  config: NativeRequestConfig,
) {
  return requestClient.post<string>('/product/property/create', data, config);
}
export function updateProperty(
  data: PropertyEdit & Version,
  config: NativeRequestConfig,
) {
  return requestClient.put<true>('/product/property/update', data, config);
}
export function deleteProperty(params: Version, config: NativeRequestConfig) {
  return requestClient.delete<true>('/product/property/delete', {
    ...config,
    params,
  });
}
