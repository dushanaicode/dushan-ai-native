import inspect
import os

from fastapi import APIRouter, Depends, File, Request, UploadFile

from framework.starter_di.public import DiDependency
from framework.starter_protection.public import ProtectionSubject, RateLimitRule, rate_limit
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.service.file.file_service import FileService

app_file_controller = APIRouter(prefix="/file", tags=["用户 App - 文件上传"])


class AppFileController:
    """用户 App - 会员头像上传控制器。"""

    @staticmethod
    def _member_rate_limit_subject(bound: inspect.BoundArguments) -> ProtectionSubject:
        """按已登录会员主体构造限流主体。"""
        session = bound.arguments["security"].require()
        return ProtectionSubject(
            kind="principal",
            identifier=session.account_id,
            realm=session.realm.value,
        )

    @staticmethod
    @app_file_controller.post(
        "/avatar-upload",
        summary="上传会员头像",
        description="仅限已登录会员上传头像图片（PNG/JPEG/GIF/WebP，最大 2 MiB）",
    )
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @rate_limit(
        "infra.app_file.avatar_upload",
        subject=_member_rate_limit_subject,
        rules=(RateLimitRule(algorithm="fixed", capacity=10, window_ms=60000),),
    )
    async def upload_avatar(
        request: Request,
        file: UploadFile = File(..., description="上传的头像图片"),
        file_service: FileService = Depends(DiDependency(FileService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[str]:
        """按服务端固定的头像用途校验并上传，不接收客户端用途、目录、配置或可见性参数。"""
        content = await file.read(FileUploadUsageEnum.AVATAR.max_size + 1)
        original_filename = os.path.basename(file.filename) if file.filename else None
        file_url = await file_service.create_app_avatar_file(
            content=content,
            name=original_filename,
        )
        return Result.success(data=file_url)
