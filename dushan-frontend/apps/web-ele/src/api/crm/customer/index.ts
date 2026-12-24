import type { Contact } from '#/api/crm/contact';
import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export type Stage = 'CUSTOMER' | 'LEAD';
export type Due = 'future' | 'overdue' | 'pending' | 'today';
export interface Profile {
  name: string;
  source: null | string;
}
export interface Version {
  id: string;
  version: number;
}
export interface Customer extends Profile, Version {
  stage: Stage;
  convertedAt: null | string;
  nextFollowDate: null | string;
  due: Exclude<Due, 'pending'> | null;
}
export interface Detail extends Customer {
  contacts: Contact[];
}
export interface CustomerQuery extends PageParam {
  name?: string;
  stage?: Stage;
  due?: Due;
}

export async function getCustomerPage(
  params: CustomerQuery,
  config: NativeRequestConfig,
) {
  return parsePageResult<Customer>(
    await requestClient.get<PageResult<Customer>>('/crm/customer/page', {
      ...config,
      params,
    }),
  );
}

export function getCustomer(id: string, config: NativeRequestConfig) {
  return requestClient.get<Detail>('/crm/customer/get', {
    ...config,
    params: { id },
  });
}
export function createCustomer(data: Profile, config: NativeRequestConfig) {
  return requestClient.post<string>('/crm/customer/create', data, config);
}
export function updateCustomer(
  data: Profile & Version,
  config: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/crm/customer/update', data, config);
}
export function convertCustomer(data: Version, config: NativeRequestConfig) {
  return requestClient.put<string>('/crm/customer/convert', data, config);
}
