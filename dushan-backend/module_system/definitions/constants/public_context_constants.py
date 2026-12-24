class PublicContextConstants:
    AUTHENTICATION = "system.auth"
    SOCIAL_LOGIN = "system.auth.social"
    SMS_CALLBACK = "system.sms.callback"
    MEMBER_AUTHENTICATION = "member.auth"
    MEMBER_SOCIAL_LOGIN = "member.auth.social"

    NAMES = frozenset(
        {
            AUTHENTICATION,
            SOCIAL_LOGIN,
            SMS_CALLBACK,
            MEMBER_AUTHENTICATION,
            MEMBER_SOCIAL_LOGIN,
        }
    )
