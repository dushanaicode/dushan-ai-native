from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from framework.starter_security.definitions.enums.security_realm import SecurityRealm

type IdentityId = Annotated[str, Field(strict=True, min_length=1, max_length=256)]


class LoginSession(BaseModel):
    """业务提供者从当前权威数据构建的会话，尚须由 Security 校验后才可绑定。

    resolve 每次必须读取撤销、会话族、账号启用及凭据版本；不能只返回旧缓存。
    authorization_revision 必须涵盖此身份的权限、角色及授权关系版本。
    不保存明文 token、密码、Cookie、外部 access_token 或完整用户资料。
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)

    application_id: IdentityId
    domain: IdentityId
    token_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_id: IdentityId
    family_id: IdentityId
    # Database BaseDO 的 creator/updater 契约为 String(64)，这里拒绝而不截断。
    account_id: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    realm: SecurityRealm
    expires_at: AwareDatetime
    revoked: bool
    account_enabled: bool
    credential_revision: int = Field(ge=1)
    current_credential_revision: int = Field(ge=1)
    authorization_revision: IdentityId
    scopes: frozenset[str]
    dept_id: IdentityId | None = None

    @model_validator(mode="after")
    def validate_authority(self):
        if self.realm is SecurityRealm.CLIENT and self.dept_id is not None:
            raise ValueError("客户端主体不能携带部门标识")
        return self

    def __repr_args__(self):
        return iter(())
