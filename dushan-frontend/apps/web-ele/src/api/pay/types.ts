import { createRandomId } from '#/utils/random-id';

export interface Version {
  id: string;
  version: number;
}
export type Status = 0 | 1;
export type Product = 'ALI_PC' | 'MOCK' | 'WX_NATIVE';
export const orderStates = [
  'OPEN',
  'CLOSING',
  'PAID',
  'CLOSED',
  'REFUNDING',
  'REFUNDED',
] as const;
export type OrderState = (typeof orderStates)[number];

export function newRequestKey() {
  return createRandomId().toUpperCase();
}
