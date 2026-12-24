from framework.starter_di.public import service
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider
from module_trade.definitions.constants.trade_job_constants import ORDER_RECEIVE, ORDER_RECONCILE


@service(providers=[WorkloadCapabilityProvider])
class TradeWorkloadCapabilityProvider(WorkloadCapabilityProvider):
    def capabilities(self):
        read = frozenset({"select"})
        change = frozenset({"select", "update"})
        shared = {
            "pay_app": read,
            "pay_order": read,
            "trade_order": change,
            "trade_order_log": frozenset({"insert", "select"}),
        }
        resources = {
            ORDER_RECONCILE: {**shared, "product_spu": change, "product_sku": change},
            ORDER_RECEIVE: {
                **shared,
                "trade_refund": read,
                "infra_config_type": read,
                "infra_config_data": read,
            },
        }
        return {
            key: {"source": "module_trade", "additional_sources": (), "resources": tables}
            for key, tables in resources.items()
        }

    def protected_resources(self):
        return frozenset()

    def additional_capability_sources(self):
        return {}
