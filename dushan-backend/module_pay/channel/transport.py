import asyncio
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context, ContextVar
from typing import ParamSpec, TypeVar

import httpx
from cryptography.exceptions import InvalidSignature, InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from framework.common.exception import ServiceException
from framework.common.utils import CleanupUtils
from framework.starter_di.public import Inject, post_construct_hook, pre_destroy_hook, service
from module_pay.channel.contract import (
    Binding,
    Failure,
    PaymentFact,
    PaymentRequest,
    RefundFact,
    RefundRequest,
)
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.pay_settings import PaySettings
from module_pay.config.pay_startup import PayStartup
from module_pay.config.wechat_settings import WechatSettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes
from module_pay.definitions.enums.channel_result_enum import ChannelResult

P = ParamSpec("P")
T = TypeVar("T")
type Headers = tuple[tuple[bytes, bytes], ...]


@service
class PayTransport:
    MAX_CHANNEL_ID = 9_223_372_036_854_775_807
    settings: PaySettings = Inject()

    @post_construct_hook
    async def start(self) -> None:
        cfg = self.settings
        self.client = httpx.AsyncClient(
            verify=True,
            trust_env=False,
            follow_redirects=False,
            limits=httpx.Limits(
                max_connections=cfg.max_connections, max_keepalive_connections=cfg.max_connections
            ),
            timeout=httpx.Timeout(
                connect=cfg.connect_timeout_seconds,
                read=cfg.read_timeout_seconds,
                write=cfg.write_timeout_seconds,
                pool=cfg.pool_timeout_seconds,
            ),
        )
        self._pool = ThreadPoolExecutor(cfg.crypto_concurrency, thread_name_prefix="pay-crypto")
        self._slots = asyncio.BoundedSemaphore(cfg.crypto_concurrency)
        self._workers: set[asyncio.Future] = set()
        self._requests: set[asyncio.Task] = set()
        self._closing = False
        self._sending = ContextVar("pay_http", default=False)
        self._loggers = tuple(
            logging.getLogger(name)
            for name in (
                "httpx",
                "httpcore.http11",
                "httpcore.connection",
                "httpcore.http2",
            )
        )
        for logger in self._loggers:
            logger.addFilter(self._allow_log)

    def _allow_log(self, record: logging.LogRecord) -> bool:
        # 传输库调试输出含原始响应头，仅抑制本实例请求期间的传输日志。
        return not self._sending.get()

    @pre_destroy_hook
    async def close(self) -> None:
        self._closing = True
        error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
            self._close, "pay.close"
        )
        CleanupUtils.raise_collected_cleanup_errors(
            "pay.close", [] if error is None else [error], caller_cancellation=cancellation
        )

    async def _close(self) -> None:
        token = self._sending.set(True)
        try:
            # 连接池关闭不会等待正在读取的响应体。先停止本传输持有的请求任务。
            if self._requests:
                for pending in self._requests:
                    pending.cancel()
                await asyncio.wait(self._requests)
            await self.client.aclose()
        finally:
            self._sending.reset(token)
            for logger in self._loggers:
                logger.removeFilter(self._allow_log)
            if self._workers:
                await asyncio.wait(self._workers)
            self._pool.shutdown(wait=True, cancel_futures=True)

    def _finished(self, work: asyncio.Future) -> None:
        self._workers.remove(work)
        self._slots.release()
        # 调用方已取消时，工作仍须结束并取回异常，不让事件循环输出报文。
        if not work.cancelled():
            work.exception()

    async def crypto(self, operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        try:
            async with asyncio.timeout(self.settings.total_timeout_seconds):
                await self._slots.acquire()
                if self._closing:
                    self._slots.release()
                    raise ServiceException(Codes.PROVIDER_UNAVAILABLE)
                # 不继承请求上下文、工作负载身份和会话。取消等待不提前归还运行中的槽。
                work = asyncio.wrap_future(
                    self._pool.submit(Context().run, operation, *args, **kwargs)
                )
                self._workers.add(work)
                work.add_done_callback(self._finished)
                return await asyncio.shield(work)
        except TimeoutError:
            error = Codes.PROVIDER_UNAVAILABLE
        except (
            InvalidSignature,
            InvalidTag,
            ValueError,
            KeyError,
            TypeError,
            RecursionError,
            OverflowError,
        ):
            # 只在解码、验签边界转换外部输入错误。离开异常块再抛出，避免携带原文。
            error = Codes.PROTOCOL_INVALID
        raise ServiceException(error)

    async def send(self, request: httpx.Request) -> tuple[int, Headers, bytes]:
        if self._closing:
            raise ServiceException(Codes.PROVIDER_UNAVAILABLE)
        pending = asyncio.create_task(
            self._send(request, self.settings.max_body_bytes), context=Context()
        )
        self._requests.add(pending)
        try:
            return await pending
        finally:
            self._requests.remove(pending)

    async def _send(self, request: httpx.Request, limit: int) -> tuple[int, Headers, bytes]:
        request.headers["User-Agent"] = self.client.headers["User-Agent"]
        request.headers["Accept-Encoding"] = "identity"
        token = self._sending.set(True)
        try:
            response = await self.client.send(request, stream=True)
            try:
                if (
                    "content-encoding" in response.headers
                    and response.headers["content-encoding"] != "identity"
                ):
                    raise ServiceException(Codes.PROTOCOL_INVALID)
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > limit:
                        raise ServiceException(Codes.PROTOCOL_INVALID)
                    data.extend(chunk)
                return response.status_code, tuple(response.headers.raw), bytes(data)
            finally:
                await response.aclose()
        except (httpx.HTTPError, OSError):
            error = Codes.PROVIDER_UNAVAILABLE
        finally:
            self._sending.reset(token)
        raise ServiceException(error)

    @staticmethod
    def rsa_keys(
        cfg: WechatSettings | AlipaySettings,
    ) -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
        field = "private_key"
        try:
            merchant = serialization.load_pem_private_key(
                cfg.private_key.get_secret_value().encode(), password=None
            )
            if not isinstance(merchant, rsa.RSAPrivateKey) or merchant.key_size != 2048:
                raise ValueError
            field = "platform_public_key"
            platform = serialization.load_pem_public_key(
                cfg.platform_public_key.get_secret_value().encode()
            )
            if (
                not isinstance(platform, rsa.RSAPublicKey)
                or platform.key_size != 2048
                or platform == merchant.public_key()
            ):
                raise ValueError
            return merchant, platform
        except (TypeError, ValueError, UnsupportedAlgorithm):
            path = f"config.models.pay.credentials.{cfg.credential_ref}.{field}"
        PayStartup.invalid(path)

    @staticmethod
    def check_binding(binding: Binding, cfg: WechatSettings | AlipaySettings) -> None:
        if (binding.product, binding.merchant_no, binding.gateway_app_id) != (
            cfg.product,
            cfg.merchant_no,
            cfg.gateway_app_id,
        ):
            raise ServiceException(Codes.BINDING_INVALID)

    @staticmethod
    def sign(key: rsa.RSAPrivateKey, message: bytes) -> bytes:
        return key.sign(message, padding.PKCS1v15(), hashes.SHA256())

    @staticmethod
    def verify(key: rsa.RSAPublicKey, signature: bytes, message: bytes) -> None:
        key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())

    @staticmethod
    def unique[K, V](pairs: list[tuple[K, V]]) -> dict[K, V]:
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError
        return data

    @staticmethod
    def _invalid_number(value: str) -> None:
        raise ValueError

    @classmethod
    def decode(cls, body: bytes) -> dict:
        obj = json.loads(
            body.decode("utf-8"), object_pairs_hook=cls.unique, parse_constant=cls._invalid_number
        )
        if not isinstance(obj, dict):
            raise ValueError
        return obj

    @staticmethod
    def failure(error: ServiceException) -> Failure:
        if error.error_code == Codes.FACT_MISMATCH:
            return "FACT_MISMATCH"
        if error.error_code == Codes.PROVIDER_UNAVAILABLE:
            return "PROVIDER_UNAVAILABLE"
        if error.error_code == Codes.PROTOCOL_INVALID:
            return "PROTOCOL_INVALID"
        raise error

    @staticmethod
    def rejected(request: PaymentRequest | RefundRequest) -> PaymentFact | RefundFact:
        return PayTransport._unconfirmed(request, ChannelResult.REJECTED, "PROVIDER_REJECTED")

    @staticmethod
    def unknown(
        request: PaymentRequest | RefundRequest, failure: Failure
    ) -> PaymentFact | RefundFact:
        return PayTransport._unconfirmed(request, ChannelResult.UNKNOWN, failure)

    @staticmethod
    def _unconfirmed(
        request: PaymentRequest | RefundRequest, result: ChannelResult, failure: Failure
    ) -> PaymentFact | RefundFact:
        payment = request.payment if isinstance(request, RefundRequest) else request
        data = dict(
            binding=payment.binding,
            out_trade_no=payment.out_trade_no,
            trade_no=None,
            amount_fen=None,
            currency=None,
            occurred_at=None,
            result=result,
            verified={"SIGNATURE"} if result == ChannelResult.REJECTED else frozenset(),
            failure=failure,
        )
        if isinstance(request, RefundRequest):
            return RefundFact(
                **data,
                out_refund_no=request.out_refund_no,
                original_amount_fen=None,
                channel_refund_no=None,
            )
        return PaymentFact(**data)
