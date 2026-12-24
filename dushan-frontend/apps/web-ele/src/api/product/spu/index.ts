// cspell:words skus
import type { Version } from '../types';

import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';
export const fulfillmentTypes = ['MANUAL', 'EXPRESS'] as const;
export type FulfillmentType = (typeof fulfillmentTypes)[number];
export const SaleStatus = { OFF: 0, ON: 1 } as const;
export type Status = (typeof SaleStatus)[keyof typeof SaleStatus];
export interface Pair {
  propertyId: string;
  valueId: string;
}
export interface Spec extends Pair {
  propertyName: string;
  valueName: string;
}
interface SkuFields {
  priceFen: number;
  marketPriceFen: null | number;
  costPriceFen: null | number;
  stock: number;
  barcode: null | string;
  imageUrl: null | string;
}
export interface SkuEdit extends SkuFields {
  id: null | string;
  specs: Pair[];
}
interface StockSummary {
  readonly reservedStock: number;
  readonly availableStock: number;
}
export interface Sku extends SkuFields, StockSummary {
  id: string;
  specs: Spec[];
}
interface Basic {
  name: string;
  categoryId: string;
  brandId: null | string;
  sort: number;
}
export interface SpuEdit extends Basic {
  fulfillmentType: FulfillmentType;
  description: null | string;
  imageUrls: string[];
  skus: SkuEdit[];
}
export interface SpuRow extends Basic, StockSummary, Version {
  categoryName: string;
  brandName: null | string;
  minPriceFen: number;
  maxPriceFen: number;
  status: Status;
  coverUrl: null | string;
  skuCount: number;
  totalStock: number;
}
export interface SpuDetail extends SpuRow {
  fulfillmentType: FulfillmentType;
  description: null | string;
  imageUrls: string[];
  skus: Sku[];
}
export interface SpuQuery extends PageParam {
  keyword?: string;
  categoryId?: string;
  brandId?: string;
  status?: Status;
}
export async function getSpuPage(
  params: SpuQuery,
  config: NativeRequestConfig,
) {
  return parsePageResult<SpuRow>(
    await requestClient.get<PageResult<SpuRow>>('/product/spu/page', {
      ...config,
      params,
    }),
  );
}
export function getSpu(id: string, config: NativeRequestConfig) {
  return requestClient.get<SpuDetail>('/product/spu/get', {
    ...config,
    params: { id },
  });
}
export function updateSpuStatus(
  data: Version & { status: Status },
  config: NativeRequestConfig,
) {
  return requestClient.put<true>('/product/spu/update-status', data, config);
}
export function createSpu(data: SpuEdit, config: NativeRequestConfig) {
  return requestClient.post<string>('/product/spu/create', data, config);
}
export function updateSpu(
  data: SpuEdit & Version,
  config: NativeRequestConfig,
) {
  return requestClient.put<true>('/product/spu/update', data, config);
}
export function deleteSpu(params: Version, config: NativeRequestConfig) {
  return requestClient.delete<true>('/product/spu/delete', {
    ...config,
    params,
  });
}
