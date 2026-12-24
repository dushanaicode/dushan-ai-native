import type { SwitchStatusValue } from '#/constants/status';

const CANONICAL_SNOWFLAKE_ID_PATTERN = /^[1-9]\d{0,18}$/;
const SIGNED_BIGINT_MAX = 9_223_372_036_854_775_807n;

export interface MemberStatusUpdateReqVO {
  id: string;
  status: SwitchStatusValue;
}

/** 严格校验会员子资源状态切换载荷：id 须为 64 位有符号正整数范围内的规范十进制字符串，status 须为整型 0 或 1。 */
export function normalizeMemberStatusUpdate(
  data: MemberStatusUpdateReqVO,
  resourceLabel: string,
): MemberStatusUpdateReqVO {
  if (
    typeof data.id !== 'string' ||
    !CANONICAL_SNOWFLAKE_ID_PATTERN.test(data.id)
  ) {
    throw new TypeError(`${resourceLabel}编号必须为规范十进制字符串`);
  }
  if (BigInt(data.id) > SIGNED_BIGINT_MAX) {
    throw new TypeError(`${resourceLabel}编号超出 64 位有符号整数上限`);
  }
  if (data.status !== 0 && data.status !== 1) {
    throw new TypeError(`${resourceLabel}状态必须为整型 0（关闭）或 1（开启）`);
  }
  return {
    id: data.id,
    status: data.status,
  };
}
