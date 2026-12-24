from framework.starter_mq.public import MessageNotAccepted


class DeliveryDefiniteFailure(MessageNotAccepted):
    """确认本次投递未发出或厂商未受理，允许按策略重试。"""
