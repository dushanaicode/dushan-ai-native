import asyncio
import re
from typing import Literal

from fastapi import Request
from pydantic import ValidationError
from starlette.requests import ClientDisconnect

from framework.common.exception import BaseBusinessException, ServiceException
from framework.starter_di.public import Inject, post_construct_hook, service
from framework.starter_protection.public import ProtectionService, ProtectionSubject
from module_pay.channel.contract import (
    Binding,
    NotifyRequest,
    PayChannel,
    PayFactReceiver,
    RefundFact,
)
from module_pay.config.pay_settings import PaySettings
from module_pay.dal.mapper.pay_app_mapper import PayAppMapper
from module_pay.dal.mapper.pay_channel_mapper import PayChannelMapper
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes
from module_pay.definitions.constants.pay_types import APP_CODES
from module_pay.definitions.enums.product_enum import Product
from module_system.api.auth.workload_api import WorkloadApi


@service
class NotifyHandler:
    settings: PaySettings = Inject()
    protection: ProtectionService = Inject()
    workloads: WorkloadApi = Inject()
    channels: PayChannelMapper = Inject()
    apps: PayAppMapper = Inject()
    adapters: list[PayChannel] = Inject()
    receiver: PayFactReceiver = Inject()

    @post_construct_hook
    def start(self) -> None:
        self._slots = asyncio.BoundedSemaphore(self.settings.max_connections)

    async def _binding(self, channel_id: int, product: Product) -> Binding:
        row = await self.channels.by_id(channel_id)
        if row is None or row.product != product:
            raise ServiceException(Codes.BINDING_INVALID)
        app = await self.apps.by_id(row.app_id)
        if app is None or app.app_code not in APP_CODES:
            raise ServiceException(Codes.BINDING_INVALID)
        # 停用不改变在途回调责任。路径不能决定收款主体。
        return Binding(
            channel_id=row.id,
            app_id=app.id,
            product=product,
            merchant_no=row.merchant_no,
            gateway_app_id=row.gateway_app_id,
            credential_ref=row.credential_ref,
        )

    async def receive(
        self,
        request: Request,
        channel_id: str,
        product: Product,
        kind: Literal["PAYMENT", "REFUND"],
    ) -> int:
        if self._slots.locked():
            return 429
        try:
            # 微信要求五秒内应答，为返回响应预留两百毫秒。
            deadline = self.settings.total_timeout_seconds
            if product == Product.WX_NATIVE:
                deadline = min(deadline, 4.8)
            async with self._slots, asyncio.timeout(deadline):
                # 使用应用限流配额，不能依赖未验签的路径或表单提供身份。
                quota = await self.protection.rate_limiter.acquire(
                    "pay.notify", ProtectionSubject(kind="global", identifier=product.value)
                )
                if not quota.allowed:
                    return 429
                if (
                    not re.fullmatch(r"[1-9][0-9]{0,18}", channel_id)
                    or int(channel_id) > 9223372036854775807
                ):
                    return 400
                content = request.headers.getlist("content-type")
                mime = (
                    "application/json"
                    if product == Product.WX_NATIVE
                    else "application/x-www-form-urlencoded"
                )
                if len(content) != 1 or not re.fullmatch(
                    mime + r'(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
                    content[0].lower().strip(),
                ):
                    return 415
                lengths = request.headers.getlist("content-length")
                if lengths and (len(lengths) != 1 or not re.fullmatch("[0-9]{1,19}", lengths[0])):
                    return 400
                limit = self.settings.max_body_bytes
                if lengths and int(lengths[0]) > limit:
                    return 413
                body = bytearray()
                async for part in request.stream():
                    if len(body) + len(part) > limit:
                        return 413
                    body.extend(part)
                if not body or (lengths and len(body) != int(lengths[0])):
                    return 400
                async with self.workloads.scope("pay.notify.lookup"):
                    binding = await self._binding(int(channel_id), product)
                matches = [channel for channel in self.adapters if channel.product == product]
                if len(matches) != 1:
                    return 503
                fact = await matches[0].parse_notify(
                    NotifyRequest(
                        binding=binding,
                        kind=kind,
                        headers=tuple(request.headers.raw),
                        body=bytes(body),
                    )
                )
                async with self.workloads.scope("pay.notify.accept"):
                    if await self._binding(binding.channel_id, product) != binding:
                        return 503
                    if isinstance(fact, RefundFact):
                        result = await self.receiver.accept_refund(fact)
                    else:
                        result = await self.receiver.accept_payment(fact)
                if result in ("COMMITTED", "DUPLICATE"):
                    return 204
                return 400 if result == "REJECTED" else 503
        except (ClientDisconnect, ValidationError):
            return 400
        except ServiceException as error:
            if error.error_code in (
                Codes.PROTOCOL_INVALID,
                Codes.BINDING_INVALID,
                Codes.FACT_MISMATCH,
            ):
                return 400
            return 503
        except (BaseBusinessException, TimeoutError):
            return 503
