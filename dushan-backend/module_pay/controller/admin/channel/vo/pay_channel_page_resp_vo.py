from module_pay.controller.admin.channel.vo.pay_channel_resp_vo import PayChannelRespVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.definitions.enums.product_enum import Product


class PayChannelPageRespVO(PayPageRespVO[PayChannelRespVO]):
    available_products: list[Product]
