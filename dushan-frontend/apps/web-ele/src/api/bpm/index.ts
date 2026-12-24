import type { NativeRequestConfig, PageQuery } from '#/api/response';

import { z } from '@vben/common-ui';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export const approvalId = z
  .string()
  .refine(
    (id) =>
      /^[1-9]\d{0,18}$/.test(id) && BigInt(id) <= 9_223_372_036_854_775_807n,
  );
export const entryNumber = /^[a-zA-Z0-9_-]{1,36}$/;
const bizType = 'CRM_RECEIVABLE_SETTLE';
const positive = z.number().int().positive();
const amount = positive.max(9_999_999_999);
const group = z.array(approvalId).max(100);
const rule = z
  .object({
    bizType: z.literal(bizType),
    version: positive,
    enabled: z.boolean(),
    firstUserIds: group,
    thresholdFen: amount.nullable(),
    secondUserIds: group,
    ccUserIds: group,
  })
  .strict();

export type ApprovalRule = z.infer<typeof rule>;

export function parseRule(data: unknown) {
  const parsed = rule.safeParse(data);
  if (!parsed.success) return 'invalidRule';
  const value = parsed.data;
  const { enabled, firstUserIds, thresholdFen, secondUserIds, ccUserIds } =
    value;
  if ((thresholdFen === null) !== (secondUserIds.length === 0))
    return 'pairRequired';
  if (
    (enabled || thresholdFen !== null || ccUserIds.length > 0) &&
    firstUserIds.length === 0
  )
    return 'firstRequired';
  const ids = [...firstUserIds, ...secondUserIds, ...ccUserIds];
  if (new Set(ids).size !== ids.length) return 'overlap';
  return value;
}

function checkedRule(data: unknown) {
  const value = parseRule(data);
  if (typeof value === 'string') throw new TypeError(value);
  return value;
}

export async function getApprovalRule(config: NativeRequestConfig) {
  return checkedRule(
    await requestClient.get('/bpm/rule/get', {
      ...config,
      params: { bizType },
    }),
  );
}

export async function saveApprovalRule(
  value: ApprovalRule,
  config: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  const saved = checkedRule(
    await requestClient.put('/bpm/rule/update', checkedRule(value), options),
  );
  if (saved.version !== value.version + 1) throw new TypeError('version');
  return saved;
}

const step = z.union([z.literal(1), z.literal(2)]);
const status = z.enum([
  'RUNNING',
  'APPROVED',
  'REJECTED',
  'WITHDRAWN',
  'TERMINATED',
]);
const taskStatus = z.enum(['PENDING', 'APPROVED', 'REJECTED', 'CANCELLED']);
const time = z.string().datetime();
const receipt = z.object({
  instanceId: approvalId,
  status,
  currentStep: step.nullable(),
});
const summary = receipt.extend({
  bizType: z.literal(bizType),
  receivableId: approvalId,
  entryNo: z.string().regex(entryNumber),
  customerId: approvalId,
  customerName: z.string(),
  title: z.string(),
  amountFen: amount,
  dueDate: z.string(),
  starterId: approvalId,
  starterName: z.string().nullable(),
  startedAt: time,
  finishedAt: time.nullable(),
});
const task = summary.extend({
  taskId: approvalId,
  stepNo: step,
  taskStatus,
  assignedAt: time,
  handledAt: time.nullable(),
  opinion: z.string().nullable(),
});
const mine = summary.extend({
  requestId: z.string().uuid(),
  canWithdraw: z.boolean(),
});
const cc = summary.extend({ ccId: approvalId, copiedAt: time });
const detail = summary.extend({
  ruleVersion: positive,
  thresholdFen: amount.nullable(),
  needsSecond: z.boolean(),
  steps: z
    .array(
      z.object({
        stepNo: step,
        assignees: z
          .array(
            z.object({
              userId: approvalId,
              displayName: z.string().nullable(),
              taskStatus: taskStatus.nullable(),
              assignedAt: time.nullable(),
              finishedAt: time.nullable(),
              opinion: z.string().nullable(),
            }),
          )
          .min(1),
      }),
    )
    .min(1)
    .max(2),
  copiedAt: time.nullable(),
  endBy: approvalId.nullable(),
  endReason: z.string().nullable(),
  myTaskId: approvalId.nullable(),
  canApprove: z.boolean(),
  canReject: z.boolean(),
  canWithdraw: z.boolean(),
});

export type ApprovalDetail = z.infer<typeof detail>;
export type ApprovalRow =
  | z.infer<typeof cc>
  | z.infer<typeof mine>
  | z.infer<typeof task>;
interface Query extends PageQuery {
  entryNo?: string;
}

async function page<T>(
  path: string,
  params: Query,
  config: NativeRequestConfig,
  schema: z.ZodType<T>,
) {
  const { items, total } = parsePageResult(
    await requestClient.get(path, { ...config, params }),
  );
  return { items: items.map((item) => schema.parse(item)), total };
}

export function getTodoPage(params: Query, config: NativeRequestConfig) {
  return page('/bpm/task/todo-page', params, config, task);
}

export function getDonePage(
  params: Query & { taskStatus?: 'APPROVED' | 'REJECTED' },
  config: NativeRequestConfig,
) {
  return page('/bpm/task/done-page', params, config, task);
}

export function getMyApprovalPage(
  params: Query & { requestId?: string; status?: z.infer<typeof status> },
  config: NativeRequestConfig,
) {
  return page('/bpm/instance/my-page', params, config, mine);
}

export function getCopiedPage(params: Query, config: NativeRequestConfig) {
  return page('/bpm/cc/my-page', params, config, cc);
}

export async function getApprovalDetail(
  instanceId: string,
  config: NativeRequestConfig,
) {
  const data = detail.parse(
    await requestClient.get('/bpm/instance/get', {
      ...config,
      params: { instanceId: approvalId.parse(instanceId) },
    }),
  );
  if (data.instanceId !== instanceId) throw new TypeError('instanceId');
  return data;
}

export type ApprovalAction = 'approve' | 'reject' | 'withdraw';
type Command =
  | { action: 'approve'; opinion: null | string; taskId: string }
  | { action: 'reject'; opinion: string; taskId: string }
  | { action: 'terminate'; instanceId: string; reason: string }
  | { action: 'withdraw'; instanceId: string };

export async function submitApproval(
  command: Command,
  config: NativeRequestConfig,
) {
  const { action, ...body } = command;
  const resource = 'taskId' in body ? 'task' : 'instance';
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return receipt.parse(
    await requestClient.put(`/bpm/${resource}/${action}`, body, options),
  );
}
