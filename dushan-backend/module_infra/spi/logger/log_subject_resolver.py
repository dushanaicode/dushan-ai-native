from framework.common.contracts import SnowflakeId
from framework.common.enums import UserTypeEnum
from framework.common.exception import IllegalArgumentException
from framework.starter_security.public import SecurityRealm

ANONYMOUS_USER_TYPE: int = 0
ADMIN_DOMAIN: str = "admin"
MEMBER_DOMAIN: str = "member"
CLIENT_PRINCIPAL_PREFIX: str = "client:"
_NON_ANONYMOUS_USER_TYPES: frozenset[int] = frozenset(
    {
        UserTypeEnum.MEMBER.code,
        UserTypeEnum.ADMIN.code,
        UserTypeEnum.CLIENT.code,
    }
)


def _parse_account_id(value: object, *, allow_zero: bool) -> int:
    """将主体编号解析为有界整数，拒绝布尔值、前导零、空白与越界值。"""
    formatter = SnowflakeId.format_cursor if allow_zero else SnowflakeId.format
    try:
        return int(formatter(value))
    except ValueError as error:
        raise IllegalArgumentException(msg="审计主体编号无效") from error


def resolve_record_subject(
    account_id: str | int | None,
    domain: str | None,
    realm: str | None,
) -> tuple[int | None, int]:
    """按可信主体的编号、认证域与领域投影为 (user_id, user_type)，拒绝缺域、缺领域与身份矛盾。"""
    if account_id is None:
        if domain is not None or realm is not None:
            raise IllegalArgumentException(msg="匿名审计记录不能携带认证域或主体领域")
        return None, ANONYMOUS_USER_TYPE
    if domain is None:
        raise IllegalArgumentException(msg="非匿名审计记录缺少认证域")
    if realm is None:
        raise IllegalArgumentException(msg="非匿名审计记录缺少主体领域")
    if realm == SecurityRealm.CLIENT.value:
        if domain != ADMIN_DOMAIN:
            raise IllegalArgumentException(msg="机器客户端审计记录的认证域无效")
        raw_id: str | int = (
            account_id.removeprefix(CLIENT_PRINCIPAL_PREFIX)
            if isinstance(account_id, str) and account_id.startswith(CLIENT_PRINCIPAL_PREFIX)
            else account_id
        )
        return _parse_account_id(raw_id, allow_zero=False), UserTypeEnum.CLIENT.code
    if realm == SecurityRealm.ACCOUNT.value:
        if isinstance(account_id, str) and account_id.startswith(CLIENT_PRINCIPAL_PREFIX):
            raise IllegalArgumentException(msg="人员主体审计记录不能使用机器客户端标识")
        if domain == ADMIN_DOMAIN:
            return _parse_account_id(account_id, allow_zero=True), UserTypeEnum.ADMIN.code
        if domain == MEMBER_DOMAIN:
            return _parse_account_id(account_id, allow_zero=True), UserTypeEnum.MEMBER.code
        raise IllegalArgumentException(msg="审计记录认证域未知")
    raise IllegalArgumentException(msg="审计记录主体领域未知")


def normalize_audit_subject(user_id: int | None, user_type: int | None) -> tuple[int | None, int]:
    """校验日志写入契约的主体组合；仅匿名主体可映射为用户类型 0。"""
    if user_id is None:
        if user_type is None or (type(user_type) is int and user_type == ANONYMOUS_USER_TYPE):
            return None, ANONYMOUS_USER_TYPE
        raise IllegalArgumentException(msg="匿名审计日志不能指定非匿名用户类型")
    if type(user_id) is not int:
        raise IllegalArgumentException(msg="审计主体编号无效")
    parsed_user_id = _parse_account_id(user_id, allow_zero=True)
    if user_type is None:
        raise IllegalArgumentException(msg="审计主体不完整：已提供用户编号但缺少用户类型")
    if type(user_type) is not int or user_type not in _NON_ANONYMOUS_USER_TYPES:
        raise IllegalArgumentException(msg="审计主体用户类型无效")
    return parsed_user_id, user_type
