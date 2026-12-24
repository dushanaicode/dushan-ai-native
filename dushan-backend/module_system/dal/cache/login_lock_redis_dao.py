import hashlib

from framework.starter_cache.public import BaseCacheDAO
from framework.starter_di.public import Inject, dao
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants


@dao
class LoginLockRedisDAO(BaseCacheDAO):
    """同一锁定标识的计数、锁定及成功清零均为原子操作；统计窗口从首次失败开始。"""

    settings: LoginLockSettings = Inject()

    _LOCKED = """
if redis.call('HGET', KEYS[1], 'locked') == '1' then
    return math.max(1, redis.call('TTL', KEYS[1]))
end
"""
    _REMAINING = _LOCKED + "return 0"
    _FAILURE = (
        _LOCKED
        + """
local failures = redis.call('HINCRBY', KEYS[1], 'failures', 1)
if failures == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[2])
end
if failures >= tonumber(ARGV[1]) then
    redis.call('DEL', KEYS[1])
    redis.call('HSET', KEYS[1], 'locked', '1')
    redis.call('EXPIRE', KEYS[1], ARGV[3])
    return tonumber(ARGV[3])
end
return 0
"""
    )
    _SUCCESS = (
        _LOCKED
        + """
redis.call('DEL', KEYS[1])
return 0
"""
    )

    def __init__(self):
        super().__init__(SystemCacheKeyConstants.LOGIN_LOCK)

    async def _execute(self, identifier: str, script: str, args: tuple[int, ...] = ()) -> int:
        digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
        return await self._cache_handler.eval_atomic(self.cache_key, (digest,), script, args)

    async def remaining_seconds(self, identifier: str) -> int:
        return await self._execute(identifier, self._REMAINING)

    async def record_failure(self, identifier: str) -> int:
        return await self._execute(
            identifier,
            self._FAILURE,
            (
                self.settings.max_failures,
                self.settings.failure_window_seconds,
                self.settings.lock_seconds,
            ),
        )

    async def record_success(self, identifier: str) -> int:
        # 验密期间可能被并发失败请求锁定；成功请求不能清除该锁。
        return await self._execute(identifier, self._SUCCESS)
