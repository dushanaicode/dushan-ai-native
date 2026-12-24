import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';

export namespace MemberConfigApi {
  export interface ConfigRespVO {
    deletionRetentionDays: number;
    id: null | string;
    pointExpireType: number;
    pointExpireValue: number;
    pointTradeDeductEnable: boolean;
    pointTradeDeductMaxPrice: number;
    pointTradeDeductUnitPrice: number;
    pointTradeGivePoint: number;
  }

  export type ConfigValues = Omit<ConfigRespVO, 'id'>;

  export type ConfigSaveReqVO = Partial<ConfigValues> & {
    original: Partial<ConfigValues>;
  };
}

/** 获取本应用的会员积分配置。 */
export function getMemberConfig(config?: NativeRequestConfig) {
  return requestClient.get<MemberConfigApi.ConfigRespVO>(
    '/member/config/get',
    config,
  );
}

/** 保存本应用的会员积分配置。 */
export function saveMemberConfig(
  data: MemberConfigApi.ConfigSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/config/save', data, config);
}
