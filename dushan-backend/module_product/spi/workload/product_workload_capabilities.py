from framework.starter_di.public import service
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(providers=[WorkloadCapabilityProvider])
class ProductWorkloadCapabilities(WorkloadCapabilityProvider):
    def capabilities(self):
        tables = (
            "product_category",
            "product_brand",
            "product_property",
            "product_property_value",
            "product_spu",
            "product_sku",
            "product_sku_value",
            "product_spu_image",
        )
        return {
            "product.catalog.read": {
                "source": "module_product",
                "additional_sources": (),
                "resources": {table: frozenset({"select"}) for table in tables},
            }
        }

    def protected_resources(self):
        return frozenset()

    def additional_capability_sources(self):
        return {}
