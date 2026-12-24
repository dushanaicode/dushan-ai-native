from framework.starter_cache.public import CacheKey, CacheKeyContainer
from framework.starter_di.public import (
    framework,
)


@framework(providers=[CacheKeyContainer])
class SystemCacheKeyConstants(CacheKeyContainer):
    LOGIN_LOCK = CacheKey(
        key="system:login_lock",
        remark="账号登录失败计数及临时锁定，原子脚本管理统计窗口与锁定过期",
        client_name="default",
    )
    QR_LOGIN = CacheKey(
        key="system:qr_login",
        remark="第一方扫码登录票据，原子状态及浏览器/会话绑定",
        client_name="default",
    )
    SOCIAL_CALLBACK_RELAY = CacheKey(
        key="system:social_callback_relay",
        remark="按服务端state转交厂商表单回调",
        client_name="default",
        default_ttl_seconds=300,
    )
    EMAIL_PASSWORD_RESET = CacheKey(
        key="system:email_password_reset",
        remark="邮箱找回密码校验与发送计数",
        client_name="default",
        default_ttl_seconds=86400,
    )
    SMS_CODE_ATTEMPTS = CacheKey(
        key="system:sms_code_attempts",
        remark="单条短信验证码的校验次数，原子脚本按有效期设置过期",
        client_name="default",
    )
    WEBSOCKET_TICKET = CacheKey(
        key="system:websocket_ticket",
        remark="一次性 WebSocket 会话票据",
        client_name="default",
        default_ttl_seconds=60,
    )
    DEPT_CHILDREN_ID_LIST = CacheKey(
        key="system:dept_children_ids",
        remark="指定部门的所有子部门编号数组",
        client_name="default",
        default_ttl_seconds=3600,
    )
    ROLE = CacheKey(
        key="system:role",
        remark="角色信息",
        client_name="default",
        default_ttl_seconds=3600,
    )
    USER_ROLE_ID_LIST = CacheKey(
        key="system:user_role_ids",
        remark="用户拥有的角色编号集合",
        client_name="default",
        default_ttl_seconds=3600,
    )
    USER_MENU_LIST = CacheKey(
        key="system:user_menu_ids",
        remark="用户拥有的菜单编号集合",
        client_name="default",
        default_ttl_seconds=3600,
    )
    MENU_ROLE_ID_LIST = CacheKey(
        key="system:menu_role_ids",
        remark="拥有指定菜单的角色编号集合",
        client_name="default",
        default_ttl_seconds=3600,
    )
    PERMISSION_MENU_ID_LIST = CacheKey(
        key="system:permission_menu_ids",
        remark="拥有权限对应的菜单编号数组",
        client_name="default",
        default_ttl_seconds=3600,
    )
    OAUTH_CLIENT = CacheKey(
        key="system:oauth_client",
        remark="OAuth2 客户端信息",
        client_name="default",
        default_ttl_seconds=3600,
    )
    OAUTH2_ACCESS_TOKEN = CacheKey(
        key="system:oauth2_access_token",
        remark="OAuth2 访问令牌",
        client_name="default",
        default_ttl_seconds=3600,
    )
    NOTIFY_TEMPLATE = CacheKey(
        key="system:notify_template",
        remark="站内信模版",
        client_name="default",
        default_ttl_seconds=3600,
    )
    MAIL_ACCOUNT = CacheKey(
        key="system:mail_account",
        remark="邮件账号",
        client_name="default",
        default_ttl_seconds=3600,
    )
    MAIL_TEMPLATE = CacheKey(
        key="system:mail_template",
        remark="邮件模版",
        client_name="default",
        default_ttl_seconds=3600,
    )
    SMS_TEMPLATE = CacheKey(
        key="system:sms_template",
        remark="短信模版",
        client_name="default",
        default_ttl_seconds=3600,
    )
    WXA_SUBSCRIBE_TEMPLATE = CacheKey(
        key="system:wxa_subscribe_template",
        remark="小程序订阅模版",
        client_name="default",
        default_ttl_seconds=3600,
    )
    SOCIAL_CLIENT = CacheKey(
        key="system:social_client",
        remark="授权客户端信息",
        client_name="default",
        default_ttl_seconds=3600,
    )
