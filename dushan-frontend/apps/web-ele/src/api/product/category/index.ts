import type { Version } from '../types';

import type { NativeRequestConfig } from '#/api/response';
import type { SwitchStatusValue } from '#/constants/status';

import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';
export interface CategoryEdit {
  name: string;
  imageUrl: null | string;
  sort: number;
  status: SwitchStatusValue;
}
export interface CategoryNew extends CategoryEdit {
  parentId: string;
}
export interface Category extends CategoryNew, Version {}
export async function getCategoryList(config: NativeRequestConfig) {
  return parseListResult<Category>(
    await requestClient.get<Category[]>('/product/category/list', config),
  );
}

export function createCategory(data: CategoryNew, config: NativeRequestConfig) {
  return requestClient.post<string>('/product/category/create', data, config);
}
export function updateCategory(
  data: CategoryEdit & Version,
  config: NativeRequestConfig,
) {
  return requestClient.put<true>('/product/category/update', data, config);
}
export function deleteCategory(params: Version, config: NativeRequestConfig) {
  return requestClient.delete<true>('/product/category/delete', {
    ...config,
    params,
  });
}
