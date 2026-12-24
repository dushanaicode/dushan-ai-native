from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_di.public import Inject, service
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(providers=[WorkloadCapabilityProvider])
class PayWorkloadCapabilities(WorkloadCapabilityProvider):
    bootstrap: BootstrapConfigProvider = Inject()

    @property
    def trade_enabled(self) -> bool:
        # 权限注册早于业务服务初始化。注入消费者会经安全服务回到权限注册。
        values, _ = self.bootstrap.get_bound_snapshot()
        return "trade" in values["modules"]["enabled"]

    def capabilities(self):
        read = frozenset({"select"})
        change = frozenset({"select", "update"})
        append = frozenset({"select", "insert"})
        binding = {"pay_app": read, "pay_channel": read}
        payment = {
            **binding,
            "pay_order": change,
            "pay_attempt": change,
            "pay_receipt": append,
            "pay_notice": append,
        }
        refund = {
            **binding,
            "pay_order": change,
            "pay_attempt": read,
            "pay_receipt": read,
            "pay_refund": change,
            "pay_notice": append,
        }
        resources = {
            "pay.notify.lookup": binding,
            "pay.notify.accept": {**payment, "pay_refund": change},
            "pay.order.sync": payment,
            "pay.refund.sync": refund,
            "pay.notice.dispatch": {
                "pay_app": read,
                "pay_order": read,
                # 按退款、实收、尝试反查事件所属的支付主单。
                "pay_attempt": read,
                "pay_receipt": read,
                "pay_refund": read,
                "pay_demo_order": change,
                "pay_notice": change,
                "pay_notice_log": frozenset({"select", "insert", "update"}),
            },
        }
        if self.trade_enabled:
            resources["pay.notice.dispatch"].update(
                trade_order=change,
                trade_refund=change,
                trade_order_log=append,
                product_spu=change,
                product_sku=change,
            )
        return {
            key: {"source": "module_pay", "additional_sources": (), "resources": tables}
            for key, tables in resources.items()
        }

    def protected_resources(self):
        return frozenset()

    def additional_capability_sources(self):
        return {}
