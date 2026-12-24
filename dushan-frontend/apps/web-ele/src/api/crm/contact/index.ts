import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';

export interface Contact {
  id: string;
  name: string;
  contactMethod: string;
}
interface SaveContact extends Omit<Contact, 'id'> {
  customerId: string;
  version: number;
}

export function createContact(data: SaveContact, config: NativeRequestConfig) {
  return requestClient.post<string>('/crm/contact/create', data, config);
}
export function updateContact(
  data: Contact & SaveContact,
  config: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/crm/contact/update', data, config);
}
