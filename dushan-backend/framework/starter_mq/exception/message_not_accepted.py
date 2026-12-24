class MessageNotAccepted(Exception):
    """业务确认请求未发出或未被受理，允许按消费策略重试。"""
