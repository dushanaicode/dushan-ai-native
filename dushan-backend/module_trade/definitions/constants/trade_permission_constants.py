from module_pay.definitions.constants.pay_permissions import PayPermissions as Pay


class TradePermissions:
    ORDER_QUERY = "trade:order:query"
    ORDER_CLAIM = "trade:order:claim"
    ORDER_RELEASE = "trade:order:release"
    ORDER_SHIP = "trade:order:ship"
    ORDER_COMPLETE = "trade:order:complete"
    ORDER_CANCEL = "trade:order:cancel"
    ORDER_HANDOVER = "trade:order:handover"
    REFUND_QUERY = "trade:refund:query"
    REFUND_REVIEW = "trade:refund:review"

    ORDER_READ = (ORDER_QUERY,)
    REFUND_READ = (ORDER_QUERY, REFUND_QUERY)
    REVIEW = (*REFUND_READ, REFUND_REVIEW)
    PAYOUT = (*REVIEW, Pay.ORDER_QUERY, Pay.REFUND_QUERY, Pay.REFUND_CREATE)
    RETRY = (*PAYOUT, Pay.REFUND_RETRY)
    CANCEL = (ORDER_QUERY, ORDER_CANCEL, Pay.ORDER_QUERY, Pay.ORDER_CLOSE)
