from __future__ import annotations

from datetime import timezone
from typing import override

from framework.common.dates import DateUtils
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_system.controller.admin.sms.vo.log.sms_log_page_req_vo import SmsLogPageReqVO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper, sms_serial_available
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.sms.sms_result_classifier import (
    classify_sms_receive_message,
    normalize_sms_api_code,
)
from module_system.service.sms.bo.sms_log_create_bo import SmsLogCreateBO
from module_system.service.sms.bo.sms_receive_result_bo import SmsReceiveResultBO
from module_system.service.sms.sms_log_service import SmsLogService


@service(interface=SmsLogService)
class SmsLogServiceImpl(SmsLogService):
    sms_log_mapper: SmsLogMapper = Inject()
    date_utils: DateUtils = Inject()

    @override
    @transactional
    async def create_sms_log(self, req: SmsLogCreateBO) -> int:
        send_status = SmsSendStatusEnum.INIT.code if req.is_send else SmsSendStatusEnum.IGNORE.code
        log_obj = SmsLogDO(
            mobile=req.mobile,
            user_id=req.user_id,
            user_type=req.user_type,
            template_id=req.template.id,
            template_code=req.template.code,
            template_type=req.template.type,
            template_content=req.template_content,
            template_params=req.template_params,
            api_template_id=req.template.api_template_id,
            channel_id=req.template.channel_id,
            channel_code=req.template.channel_code,
            send_status=send_status,
            receive_status=SmsReceiveStatusEnum.INIT.code,
        )
        await self.sms_log_mapper.insert(log_obj)
        return log_obj.id

    @override
    @transactional
    async def update_sms_receive_result(self, req: SmsReceiveResultBO) -> None:
        rows = await self.sms_log_mapper.select_list_by_receive_locator(
            channel_id=req.channel_id,
            log_id=req.id,
            api_serial_no=req.api_serial_no,
        )
        if not rows:
            raise SecurityException(SecurityErrorCodes.DENIED, detail="回执日志不属于当前短信通道")
        if len(rows) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT, msg="短信回执匹配到多条发送日志，拒绝歧义更新"
            )
        row = rows[0]
        if (req.id is not None and row.id != req.id) or (
            req.api_serial_no is not None
            and row.api_serial_no is not None
            and row.api_serial_no != req.api_serial_no
        ):
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT, msg="短信回执标识与发送日志不一致"
            )

        receive_status = (
            SmsReceiveStatusEnum.SUCCESS.code if req.success else SmsReceiveStatusEnum.FAILURE.code
        )
        api_receive_code = normalize_sms_api_code(req.api_receive_code)
        conditions = [
            SmsLogDO.id == row.id,
            SmsLogDO.channel_id == req.channel_id,
            SmsLogDO.receive_status == row.receive_status,
        ]
        if row.receive_status != SmsReceiveStatusEnum.INIT.code:
            if (
                row.receive_status != receive_status
                or normalize_sms_api_code(row.api_receive_code) != api_receive_code
            ):
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT, msg="短信回执与已记录的终态或结果码不一致"
                )
            if row.api_serial_no is not None or req.api_serial_no is None:
                return
            # 同一业务结果只允许补齐空流水，保留首次回执时间和说明。
            conditions.append(SmsLogDO.api_receive_code == row.api_receive_code)
            values = {}
        else:
            values = {
                "receive_status": receive_status,
                "receive_time": (
                    req.receive_time.astimezone(timezone.utc).replace(tzinfo=None)
                    if req.receive_time.tzinfo is not None
                    else req.receive_time
                ),
                "api_receive_code": api_receive_code,
                "api_receive_msg": classify_sms_receive_message(
                    success=req.success, error_code=api_receive_code
                ),
            }
        if row.api_serial_no is None and req.api_serial_no is not None:
            values["api_serial_no"] = req.api_serial_no
            conditions.append(SmsLogDO.api_serial_no.is_(None))
            conditions.append(sms_serial_available(req.channel_id, row.id, req.api_serial_no))
        matched = await self.sms_log_mapper.update_by_condition(values, *conditions)
        if matched != 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT, msg="短信回执写入时日志状态已变化"
            )

    @override
    async def get_sms_log(self, log_id: int) -> SmsLogDO | None:
        return await self.sms_log_mapper.select_by_id(log_id)

    @override
    async def get_sms_log_page(self, page_req_vo: SmsLogPageReqVO) -> PageResult[SmsLogDO]:
        return await self.sms_log_mapper.select_page(page_req_vo)
