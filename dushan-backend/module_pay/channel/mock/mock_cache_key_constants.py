from framework.starter_cache.public import CacheKey, CacheKeyContainer
from framework.starter_di.public import conditional, framework
from module_pay.config.pay_settings import PaySettings


@conditional(lambda config: config.get_config(PaySettings).mock_enabled)
@framework(providers=[CacheKeyContainer])
class MockCacheKeyConstants(CacheKeyContainer):
    RESULT = CacheKey(
        key="pay:mock:result", client_name="default", remark="模拟渠道终态 / Mock settlement"
    )
