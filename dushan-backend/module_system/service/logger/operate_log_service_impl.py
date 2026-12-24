from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import override

from framework.common.contracts import SnowflakeId
from framework.common.enums import UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    NotFoundException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_ip.public import IpLocationService
from framework.starter_security.public import (
    LogRecordReservation,
    SecurityRealm,
)
from module_system.api.logger.dto.operate_log_create_req_dto import OperateLogCreateReqDTO
from module_system.api.logger.dto.operate_log_page_req_dto import OperateLogPageReqDTO
from module_system.controller.admin.logger.vo.operate_log.operate_log_page_req_vo import (
    OperateLogPageReqVO,
)
from module_system.dal.dataobject.logger.operate_log_do import OperateLogDO
from module_system.dal.mapper.logger.operate_log_mapper import OperateLogMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.service.logger.operate_log_service import OperateLogService


@service(interface=OperateLogService)
class OperateLogServiceImpl(OperateLogService):
    """操作日志服务实现类"""

    _CLIENT_PRINCIPAL_PREFIX = "client:"
    _PENDING_RESULT = "pending"
    _CANCELLED_RESULT = "cancelled"
    _TERMINAL_RESULTS = frozenset({"success", "failure", "cancelled"})
    _RESERVATION_LEASE_TTL = timedelta(minutes=5)

    operate_log_mapper: OperateLogMapper = Inject()
    users: AdminUserMapper = Inject()
    ip_locations: IpLocationService = Inject()
    ip_settings: IpSettings = Inject()
    database: SessionProvider = Inject()

    @override
    @transactional
    async def create_operate_log(self, req_dto: OperateLogCreateReqDTO) -> None:
        operate_log = OperateLogDO(**req_dto.model_dump(by_alias=False))
        await self.operate_log_mapper.insert(operate_log)

    @override
    async def get_operate_log_page_vo(self, req: OperateLogPageReqVO) -> PageResult[OperateLogDO]:
        return await self.operate_log_mapper.select_page_vo(req)

    @override
    async def get_operate_log_page_dto(self, req: OperateLogPageReqDTO) -> PageResult[OperateLogDO]:
        return await self.operate_log_mapper.select_page_dto(req)

    @staticmethod
    def _utc_now_naive() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)

    @staticmethod
    def _require_non_blank_str(value: object, field_label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise IllegalArgumentException(msg=f"审计上下文缺少必填字段：{field_label}")
        return value.strip()

    @staticmethod
    def _require_exact_identifier(value: object, field_label: str) -> str:
        """要求标识符为无首尾空白的非空字符串，禁止静默裁剪篡改原值。"""
        if not isinstance(value, str) or not value or value != value.strip():
            raise IllegalArgumentException(msg=f"审计上下文{field_label}无效")
        return value

    @staticmethod
    def _parse_int_id(value: object, field_label: str) -> int:
        if type(value) is bool:
            raise IllegalArgumentException(msg=f"审计上下文{field_label}格式无效")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip():
            try:
                return int(value.strip())
            except ValueError as error:
                raise IllegalArgumentException(msg=f"审计上下文{field_label}格式无效") from error
        raise IllegalArgumentException(msg=f"审计上下文缺少有效的{field_label}")

    @staticmethod
    def _parse_subject_id(value: object, *, allow_zero: bool, field_label: str) -> int:
        """按有界雪花整数规则解析操作主体编号，拒绝布尔值、空白与越界值。"""
        formatter = SnowflakeId.format_cursor if allow_zero else SnowflakeId.format
        try:
            return int(formatter(value))
        except ValueError as error:
            raise IllegalArgumentException(msg=f"审计上下文{field_label}无效") from error

    @classmethod
    def _resolve_actor(cls, operation) -> tuple[int, int]:
        """按可信操作主体领域投影为 (user_id, user_type)，拒绝未知领域与身份矛盾。"""
        if operation.identity is None:
            raise IllegalArgumentException(msg="审计上下文缺少操作主体")
        principal_id = operation.identity.principal_id
        realm = operation.realm
        if realm is SecurityRealm.ACCOUNT or realm == SecurityRealm.ACCOUNT.value:
            if isinstance(principal_id, str) and principal_id.startswith(
                cls._CLIENT_PRINCIPAL_PREFIX
            ):
                raise IllegalArgumentException(msg="人员主体审计记录不能使用机器客户端标识")
            user_id = cls._parse_subject_id(
                principal_id, allow_zero=True, field_label="操作主体编号"
            )
            return user_id, UserTypeEnum.ADMIN.code
        if realm is SecurityRealm.CLIENT or realm == SecurityRealm.CLIENT.value:
            raw_id = (
                principal_id.removeprefix(cls._CLIENT_PRINCIPAL_PREFIX)
                if isinstance(principal_id, str)
                and principal_id.startswith(cls._CLIENT_PRINCIPAL_PREFIX)
                else principal_id
            )
            client_id = cls._parse_subject_id(
                raw_id, allow_zero=False, field_label="机器客户端编号"
            )
            return client_id, UserTypeEnum.CLIENT.code
        raise IllegalArgumentException(msg="审计记录主体领域无效")

    @classmethod
    def _resolve_trace_id(cls, trace_id: object) -> str:
        """区分无链路追踪（None）与显式空白或非字符串追踪编号。"""
        if trace_id is None:
            return ""
        return cls._require_non_blank_str(trace_id, "追踪编号")

    @classmethod
    def _resolve_biz_id(cls, entry) -> int:
        """成功审计必须具备有效业务编号；失败或取消且无业务对象时允许以 0 落非空列。"""
        if entry.result == "success":
            if entry.biz_no is None:
                raise IllegalArgumentException(msg="成功审计记录缺少业务编号")
            return cls._parse_int_id(entry.biz_no, "业务编号")
        if entry.biz_no is None:
            return 0
        return cls._parse_int_id(entry.biz_no, "业务编号")

    @classmethod
    def _parse_reservation(cls, reservation: LogRecordReservation) -> tuple[int, str]:
        event_id = cls._require_exact_identifier(reservation.event_id, "预留事件编号")
        handle = cls._require_exact_identifier(reservation.handle, "预留句柄")
        record_id = cls._parse_int_id(handle, "预留句柄")
        if record_id <= 0:
            raise IllegalArgumentException(msg="审计上下文预留句柄无效")
        return record_id, event_id

    @transactional(propagation="requires_new")
    async def reserve(self, operation):
        event_id = self._require_exact_identifier(operation.event_id, "预留事件编号")
        op_type = self._require_non_blank_str(operation.type, "操作模块类型")
        sub_type = self._require_non_blank_str(operation.sub_type, "操作名")
        principal_id, user_type = self._resolve_actor(operation)
        trace_id = self._resolve_trace_id(operation.trace_id)
        request = operation.request
        user_info: dict[str, object] = {}
        if user_type == UserTypeEnum.ADMIN.code:
            user = await self.users.select_by_id(principal_id)
            if user is not None:
                user_info = {
                    "username": user.username,
                    "nickname": user.nickname,
                    "dept_id": None if user.dept_id is None else str(user.dept_id),
                }
        if request is not None and request.user_ip:
            if self.ip_settings.enabled:
                location = await self.ip_locations.lookup(request.user_ip)
                user_info.update(location=location.location, location_status=location.status)
            else:
                user_info["location_status"] = "disabled"
        entry = OperateLogDO(
            event_id=event_id,
            result=self._PENDING_RESULT,
            duration_ms=None,
            lease_until=self._utc_now_naive() + self._RESERVATION_LEASE_TTL,
            trace_id=trace_id,
            user_id=principal_id,
            user_type=user_type,
            type=op_type,
            sub_type=sub_type,
            biz_id=0,
            action="",
            extra="",
            user_info=user_info,
            request_method="" if request is None else request.request_method,
            request_url="" if request is None else request.request_url,
            user_ip="" if request is None else ("" if request.user_ip is None else request.user_ip),
            user_agent=""
            if request is None
            else ("" if request.user_agent is None else request.user_agent),
        )
        await self.operate_log_mapper.insert(entry)
        return LogRecordReservation(event_id=event_id, persistent=True, handle=str(entry.id))

    @transactional(propagation="requires_new")
    async def finalize(self, reservation, entry):
        record_id, event_id = self._parse_reservation(reservation)
        entry_event_id = self._require_exact_identifier(entry.operation.event_id, "完成事件编号")
        if entry_event_id != event_id:
            raise IllegalArgumentException(msg="审计完成事件编号与预留不匹配")
        if entry.result not in self._TERMINAL_RESULTS:
            raise IllegalArgumentException(msg=f"无效的审计终态结果：{entry.result}")
        if not isinstance(entry.action, str):
            raise IllegalArgumentException(msg="审计操作明细必须为字符串")
        biz_id = self._resolve_biz_id(entry)
        extra = "" if entry.extra is None else entry.extra
        updated = await self.operate_log_mapper.update_by_condition(
            {
                "result": entry.result,
                "duration_ms": entry.duration_ms,
                "biz_id": biz_id,
                "action": entry.action,
                "extra": extra,
                "lease_until": None,
            },
            OperateLogDO.id == record_id,
            OperateLogDO.event_id == event_id,
            OperateLogDO.result == self._PENDING_RESULT,
        )
        if updated == 1:
            return
        current = await self.operate_log_mapper.select_by_id_and_event_id_for_update(
            record_id, event_id
        )
        if current is None:
            raise NotFoundException(msg="审计预留记录不存在")
        if current.result == entry.result:
            # 重放只比对落库后的业务内容，耗时等非业务字段不参与比较。
            if (current.biz_id, current.action, current.extra) == (biz_id, entry.action, extra):
                return
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="审计事件已完成，重放的业务内容不一致",
            )
        if current.result == self._CANCELLED_RESULT:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="审计预留已取消，无法写入终态",
            )
        raise ServiceException(
            GlobalErrorCodeConstants.CONFLICT,
            msg=f"审计预留终态冲突：当前状态为 {current.result}，无法变更为 {entry.result}",
        )

    @transactional(propagation="requires_new")
    async def renew(self, reservation):
        record_id, event_id = self._parse_reservation(reservation)
        now = self._utc_now_naive()
        updated = await self.operate_log_mapper.update_by_condition(
            {"lease_until": now + self._RESERVATION_LEASE_TTL},
            OperateLogDO.id == record_id,
            OperateLogDO.event_id == event_id,
            OperateLogDO.result == self._PENDING_RESULT,
            OperateLogDO.lease_until > now,
        )
        if updated == 1:
            return
        current = await self.operate_log_mapper.select_by_id_and_event_id_for_update(
            record_id, event_id
        )
        if current is None:
            raise NotFoundException(msg="审计预留记录不存在")
        if current.result == self._PENDING_RESULT:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="审计预留租约已过期，无法续约",
            )
        raise ServiceException(
            GlobalErrorCodeConstants.CONFLICT,
            msg=f"审计预留已处于 {current.result} 状态，无法续约",
        )

    @transactional(propagation="requires_new")
    async def cancel(self, reservation):
        record_id, event_id = self._parse_reservation(reservation)
        updated = await self.operate_log_mapper.update_by_condition(
            {"result": self._CANCELLED_RESULT, "lease_until": None},
            OperateLogDO.id == record_id,
            OperateLogDO.event_id == event_id,
            OperateLogDO.result == self._PENDING_RESULT,
        )
        if updated == 1:
            return
        current = await self.operate_log_mapper.select_by_id_and_event_id_for_update(
            record_id, event_id
        )
        if current is None:
            raise NotFoundException(msg="审计预留记录不存在")
        if current.result == self._CANCELLED_RESULT:
            return
        raise ServiceException(
            GlobalErrorCodeConstants.CONFLICT,
            msg=f"审计预留已处于 {current.result} 状态，无法取消",
        )
