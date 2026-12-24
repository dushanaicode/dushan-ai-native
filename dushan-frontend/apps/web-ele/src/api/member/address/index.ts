import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';

export namespace MemberAddressApi {
  export interface AddressRespVO {
    areaId: number;
    areaName: null | string;
    createTime: string;
    defaultStatus: boolean;
    detailAddress: string;
    id: string;
    mobile: string;
    name: string;
  }
}

/** 按会员编号查询收件地址列表。 */
export async function getMemberAddressList(
  userId: string,
  config?: NativeRequestConfig,
) {
  return parseListResult<MemberAddressApi.AddressRespVO>(
    await requestClient.get<MemberAddressApi.AddressRespVO[]>(
      '/member/address/list',
      { ...config, params: { userId } },
    ),
  );
}
