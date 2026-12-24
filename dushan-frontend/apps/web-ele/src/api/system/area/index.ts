import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';

/** 地区端点（`/system/area`，要求登录，无单独权限码）。ID 均为雪花字符串。 */
export namespace SystemAreaApi {
  /** 地区节点 RespVO（树形） */
  export interface AreaNodeRespVO {
    children?: AreaNodeRespVO[];
    id: string;
    name: string;
  }
}

/** 获得地区树 */
export async function getAreaTree() {
  return parseListResult<SystemAreaApi.AreaNodeRespVO>(
    await requestClient.get<SystemAreaApi.AreaNodeRespVO[]>(
      '/system/area/tree',
    ),
  );
}

/** 获得 IP 对应的地区名 */
export async function getAreaByIp(ip: string) {
  return requestClient.get<string>('/system/area/get-by-ip', {
    params: { ip },
  });
}
