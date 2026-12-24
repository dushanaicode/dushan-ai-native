import type { NativeRequestConfig } from '#/api/response';

import { z } from '@vben/common-ui';

import { requestClient } from '#/api/request';

export const IM_CONFIG_CONFLICT = 1_005_004_000;

const imConfig = z
  .object({
    assignmentMode: z.enum(['claim', 'auto']),
    maxConcurrentPerAgent: z.number().int().min(1).max(100),
    version: z.number().int().min(1).max(2_147_483_647),
  })
  .strict();

export type ImConfig = z.infer<typeof imConfig>;

export async function getImConfig(config: NativeRequestConfig) {
  return imConfig.parse(await requestClient.get('/im/config/get', config));
}

export function saveImConfig(data: ImConfig, config: NativeRequestConfig) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<boolean>('/im/config/save', data, options);
}
