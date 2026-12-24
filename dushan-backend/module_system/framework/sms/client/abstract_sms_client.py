import asyncio
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import httpx
from loguru import logger

from framework.common.exception import IllegalArgumentException
from framework.common.utils import JsonUtils
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.framework.sms.client.sms_client import SmsClient
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties


class AbstractSmsClient(SmsClient):
    """
    短信客户端的抽象类，提供模板方法，减少子类的冗余代码

    内置能力：
    - 共享 httpx.AsyncClient（连接池复用）
    - 并发控制（信号量），防止同时发起过多请求导致超时
    - 滑动窗口限流，防止超出渠道 API 速率限制
    - 建连异常自动重试；请求发出后的结果未知异常不重试
    """

    MAX_RETRIES: int = 3
    RETRY_DELAY_SECONDS: float = 1.0
    MAX_CONCURRENT_REQUESTS: int = 5
    RETRYABLE_EXCEPTIONS: tuple = (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout)
    DEFINITE_HTTP_REJECTION_STATUS_CODES: frozenset[int] = frozenset(
        {400, 401, 403, 404, 405, 413, 414, 415, 422, 429}
    )
    RATE_LIMIT_MAX_REQUESTS: int = 0
    RATE_LIMIT_WINDOW_SECONDS: float = 60.0

    def __init__(self, properties: SmsChannelProperties):
        """初始化时传入短信渠道配置"""
        self.properties: SmsChannelProperties = properties
        self._http_client: httpx.AsyncClient = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=15.0, read=10.0, write=5.0, pool=10.0),
            limits=httpx.Limits(
                max_connections=20, max_keepalive_connections=10, keepalive_expiry=30
            ),
            transport=httpx.AsyncHTTPTransport(retries=2),
        )
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)
        self._rate_limit_timestamps: deque[float] = deque()
        self._rate_limit_lock: asyncio.Lock = asyncio.Lock()

    @property
    def http_client(self) -> httpx.AsyncClient:
        """供子类使用的共享 HTTP 客户端"""
        return self._http_client

    def init(self) -> None:
        """初始化方法（模板方法），打印初始化完成日志。此方法不建议被子类重写。"""
        logger.debug("短信渠道 {} 初始化完成", self.properties.id)

    def refresh(self, properties: SmsChannelProperties) -> None:
        """刷新配置，如果新配置与当前配置不同，则更新配置并重新初始化"""
        if properties == self.properties:
            return
        logger.info("短信渠道 {} 配置更新", properties.id)
        self.properties = properties
        self.init()

    def get_id(self) -> int:
        """获得短信渠道的编号"""
        return self.properties.id

    async def _acquire_rate_limit(self, context: str = "") -> None:
        """滑动窗口限流：锁外等待后重新加锁复查窗口容量，避免超发与取消残留。"""
        if self.RATE_LIMIT_MAX_REQUESTS <= 0:
            return
        class_name = type(self).__name__
        while True:
            wait_seconds = 0.0
            async with self._rate_limit_lock:
                now = time.monotonic()
                window_start = now - self.RATE_LIMIT_WINDOW_SECONDS
                while (
                    self._rate_limit_timestamps and self._rate_limit_timestamps[0] <= window_start
                ):
                    self._rate_limit_timestamps.popleft()
                if len(self._rate_limit_timestamps) < self.RATE_LIMIT_MAX_REQUESTS:
                    self._rate_limit_timestamps.append(now)
                    return
                oldest = self._rate_limit_timestamps[0]
                wait_seconds = oldest + self.RATE_LIMIT_WINDOW_SECONDS - now
                logger.debug(
                    "【{}】触发限流 ({}/{} 请求/{}秒), {}, 等待 {:.3f}秒",
                    class_name,
                    len(self._rate_limit_timestamps),
                    self.RATE_LIMIT_MAX_REQUESTS,
                    self.RATE_LIMIT_WINDOW_SECONDS,
                    context,
                    max(wait_seconds, 0.0),
                )
            await asyncio.sleep(wait_seconds if wait_seconds > 0 else 0.0)

    @staticmethod
    def _parse_send_response(text: str) -> dict[str, Any]:
        """无效 JSON 或重复状态字段不能证明已受理或已拒绝。"""
        try:
            return JsonUtils.parse_obj(text, dict)
        except ValueError:
            raise DeliveryUncertainFailure("短信上游响应不是有效的 JSON 对象") from None

    @staticmethod
    def _parse_send_serial_no(value: object) -> str | None:
        """与回执使用相同的流水格式，缺省仅适用于允许无流水的响应。"""
        if value is None:
            return None
        if not isinstance(value, str):
            raise DeliveryUncertainFailure("短信上游流水号类型无效")
        serial = value.strip()
        if len(serial) > 255:
            raise DeliveryUncertainFailure("短信上游流水号超出存储长度")
        return serial if serial else None

    @staticmethod
    def _classify_send_code(
        value: object, success_code: str, rejection_codes: frozenset[str]
    ) -> tuple[str, bool]:
        """只按厂商的确切状态码判定受理，不能用日志分类中的关键词推断。"""
        if not isinstance(value, str):
            raise DeliveryUncertainFailure("短信上游响应状态码类型无效")
        code = value.strip()
        if code == success_code:
            return code, True
        if code in rejection_codes:
            return code, False
        raise DeliveryUncertainFailure("短信上游响应状态码无法确认受理结果")

    @staticmethod
    def _parse_callback_json_items(
        text: str, *, allow_single_object: bool = False
    ) -> list[dict[str, Any]]:
        """解析厂商 JSON 回执载荷并拒绝空批次或非对象元素。"""
        try:
            payload = JsonUtils.loads(text)
        except ValueError:
            raise IllegalArgumentException(msg="短信回执载荷不是有效的 JSON") from None
        if isinstance(payload, dict) and allow_single_object:
            items: list[Any] = [payload]
        elif isinstance(payload, list):
            items = payload
        else:
            raise IllegalArgumentException(msg="短信回执载荷格式无效")
        if not items:
            raise IllegalArgumentException(msg="短信回执载荷不能为空")
        if not all(isinstance(item, dict) for item in items):
            raise IllegalArgumentException(msg="短信回执元素必须为 JSON 对象")
        return items

    @staticmethod
    def _parse_callback_datetime(
        raw: Any, *, field_name: str, formats: tuple[str, ...] = ()
    ) -> datetime:
        """校验回执时间戳并归一化为 UTC 朴素时间，缺失或格式非法立即拒绝。"""
        if not isinstance(raw, str) or not raw.strip():
            raise IllegalArgumentException(msg=f"短信回执缺少或非法的 {field_name}")
        candidate = raw.strip()
        parsed: datetime | None = None
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            for fmt in formats:
                try:
                    parsed = datetime.strptime(candidate, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            raise IllegalArgumentException(msg=f"短信回执 {field_name} 时间格式无效")
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed

    @staticmethod
    def _parse_callback_log_id(raw: Any, *, field_name: str) -> int:
        """校验回执中的正整数日志编号。"""
        if raw is None or isinstance(raw, bool):
            raise IllegalArgumentException(msg=f"短信回执缺少或非法的 {field_name}")
        if isinstance(raw, int):
            value = raw
        elif isinstance(raw, str):
            stripped = raw.strip()
            if not stripped:
                raise IllegalArgumentException(msg=f"短信回执缺少或非法的 {field_name}")
            try:
                value = int(stripped)
            except ValueError as error:
                raise IllegalArgumentException(msg=f"短信回执 {field_name} 必须为正整数") from error
        else:
            raise IllegalArgumentException(msg=f"短信回执 {field_name} 必须为正整数")
        if value <= 0:
            raise IllegalArgumentException(msg=f"短信回执 {field_name} 必须为正整数")
        return value

    @staticmethod
    def _parse_optional_callback_str(raw: Any, *, field_name: str) -> str | None:
        """校验回执可选字符串字段，非字符串值在入口直接报载荷错误。"""
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise IllegalArgumentException(msg=f"短信回执 {field_name} 必须为字符串")
        return raw

    async def execute_with_retry(
        self,
        coroutine_func,
        *,
        context: str = "",
        on_request_started: DeliveryRequestStartedCallback | None = None,
    ) -> httpx.Response:
        """带限流、并发控制和重试的 HTTP 请求执行器"""
        await self._acquire_rate_limit(context)
        last_exception = None
        class_name = type(self).__name__
        async with self._semaphore:
            if on_request_started is not None:
                await on_request_started()
                try:
                    return await coroutine_func()
                except self.RETRYABLE_EXCEPTIONS as error:
                    logger.warning(
                        "【{}】连接阶段失败，由持久化消息重试: {}, error={}",
                        class_name,
                        context,
                        type(error).__name__,
                    )
                    raise DeliveryDefiniteFailure(
                        f"短信上游连接失败（{type(error).__name__}）"
                    ) from error
            for attempt in range(1, self.MAX_RETRIES + 1):
                try:
                    return await coroutine_func()
                except self.RETRYABLE_EXCEPTIONS as e:
                    last_exception = e
                    if attempt < self.MAX_RETRIES:
                        logger.warning(
                            "【{}】网络异常(第{}次), {}, 错误: {}, {}秒后重试",
                            class_name,
                            attempt,
                            context,
                            type(e).__name__,
                            self.RETRY_DELAY_SECONDS,
                        )
                        await asyncio.sleep(self.RETRY_DELAY_SECONDS)
                    else:
                        logger.error(
                            "【{}】网络异常(已重试{}次仍失败), {}, 错误: {}",
                            class_name,
                            self.MAX_RETRIES,
                            context,
                            type(e).__name__,
                        )
        raise DeliveryDefiniteFailure(
            f"短信上游连接失败（{type(last_exception).__name__}）"
        ) from last_exception

    @classmethod
    def raise_for_definite_http_failure(cls, response: httpx.Response) -> None:
        """请求发出后，仅将确认未受理的 HTTP 拒绝判为明确失败；网关错误、超时与未识别状态判为结果未知。"""
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            status_code = response.status_code
            if status_code in cls.DEFINITE_HTTP_REJECTION_STATUS_CODES:
                raise DeliveryDefiniteFailure(
                    f"短信上游明确拒绝请求（HTTP {status_code}）"
                ) from error
            raise DeliveryUncertainFailure(f"短信上游响应结果未知（HTTP {status_code}）") from error
