import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { z } from '@vben/common-ui';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export type State = 'OPEN' | 'RECEIVED' | 'VOID';
export interface Entry {
  entryNo: string;
  customerId: string;
  title: string;
  amountFen: number;
  dueDate: string;
}
const instanceId = z
  .string()
  .refine(
    (id) =>
      /^[1-9]\d{0,18}$/.test(id) && BigInt(id) <= 9_223_372_036_854_775_807n,
  );
const approval = z.object({
  approvalEnabled: z.boolean(),
  approvalRuleVersion: z.number().int().positive(),
  approving: z.boolean(),
  approvalInstanceId: instanceId.nullable(),
  canViewApproval: z.boolean(),
});

export interface Receivable extends Entry, z.infer<typeof approval> {
  id: string;
  customerName: string;
  closedAt: null | string;
  overdue: boolean;
  state: State;
}
interface ReceivableQuery extends PageParam {
  state?: State;
  customerId?: string;
  entryNo?: string;
}

export async function getReceivablePage(
  params: ReceivableQuery,
  config: NativeRequestConfig,
) {
  const page = parsePageResult<Receivable>(
    await requestClient.get<PageResult<Receivable>>('/crm/receivable/page', {
      ...config,
      params,
    }),
  );
  // 缺少审批字段不能被当成停用或无在途。
  for (const row of page.items) approval.parse(row);
  return page;
}

export function createReceivable(data: Entry, config: NativeRequestConfig) {
  return requestClient.post<string>('/crm/receivable/create', data, config);
}

const submitted = z
  .object({
    result: z.literal('SUBMITTED'),
    instanceId,
  })
  .strict();

type SettleRequest =
  | { id: string; requestId: string; ruleVersion: number }
  | { id: string; requestId?: never; ruleVersion?: never };

export async function settleReceivable(
  data: SettleRequest,
  config: NativeRequestConfig,
): Promise<true | z.infer<typeof submitted>> {
  const result = await requestClient.put<unknown>(
    '/crm/receivable/settle',
    data,
    config,
  );
  return result === true ? result : submitted.parse(result);
}

export async function voidReceivable(id: string, config: NativeRequestConfig) {
  const result = await requestClient.put<unknown>(
    '/crm/receivable/void',
    { id },
    config,
  );
  return z.literal(true).parse(result);
}

/** 金额按十进制文本拆分，不对小数做乘法或舍入。 */
export function parseFen(value: string): null | number {
  if (!/^\d{1,8}(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  const fen = Number(whole + fraction.padEnd(2, '0'));
  return fen > 0 ? fen : null;
}

export function formatFen(fen: number) {
  const digits = String(fen).padStart(3, '0');
  return `${digits.slice(0, -2)}.${digits.slice(-2)}`;
}
