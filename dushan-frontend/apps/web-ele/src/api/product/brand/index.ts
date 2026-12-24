import type { Version } from '../types';

import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';
import type { SwitchStatusValue } from '#/constants/status';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';
export interface BrandEdit {
  name: string;
  logoUrl: null | string;
  sort: number;
  status: SwitchStatusValue;
}
export interface Brand extends BrandEdit, Version {}
export interface BrandQuery extends PageParam {
  name?: string;
  status?: SwitchStatusValue;
}
export async function getBrandPage(
  params: BrandQuery,
  config: NativeRequestConfig,
) {
  return parsePageResult<Brand>(
    await requestClient.get<PageResult<Brand>>('/product/brand/page', {
      ...config,
      params,
    }),
  );
}

export function createBrand(data: BrandEdit, config: NativeRequestConfig) {
  return requestClient.post<string>('/product/brand/create', data, config);
}
export function updateBrand(
  data: BrandEdit & Version,
  config: NativeRequestConfig,
) {
  return requestClient.put<true>('/product/brand/update', data, config);
}
export function deleteBrand(params: Version, config: NativeRequestConfig) {
  return requestClient.delete<true>('/product/brand/delete', {
    ...config,
    params,
  });
}
