from typing import Protocol, runtime_checkable

from module_im.controller.admin.vo import (
    MessageListReqVO,
    MessageListRespVO,
    SendMessageReqVO,
    SendReceiptRespVO,
)


@runtime_checkable
class ImMessageService(Protocol):
    async def history(self, req: MessageListReqVO) -> MessageListRespVO: ...
    async def send(self, req: SendMessageReqVO) -> SendReceiptRespVO: ...
    async def send_result(self, request_id: str) -> SendReceiptRespVO | None: ...
