from framework.starter_di.public import service
from framework.starter_websocket.public import WebSocketConstants
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(providers=[WorkloadCapabilityProvider])
class ImWorkloadCapabilities(WorkloadCapabilityProvider):
    def capabilities(self):
        return {
            "im.service.notify": {
                "source": "module_im",
                "additional_sources": (),
                "resources": {},
            },
            "im.service.eligibility": {
                "source": "module_im",
                "additional_sources": (),
                "resources": {
                    name: frozenset({"select"})
                    for name in (
                        "system_authorization_revision",
                        "system_users",
                        "system_user_role",
                        "system_role",
                        "system_menu",
                        "system_role_menu",
                    )
                },
            },
            "im.service.dispatch": {
                "source": "module_im",
                "additional_sources": (),
                "resources": {
                    "system_authorization_revision": frozenset({"select"}),
                    "im_config": frozenset({"select", "update"}),
                    "im_agent_state": frozenset({"select", "update"}),
                    "im_service_session": frozenset({"select", "update"}),
                    "im_conversation": frozenset({"select", "update"}),
                    "im_reception": frozenset({"select", "insert", "update"}),
                    "im_participant": frozenset({"select", "insert"}),
                    "im_service_event": frozenset({"select", "insert"}),
                    "member_user": frozenset({"select"}),
                },
            },
            WebSocketConstants.INVALIDATE_CAPABILITY: {
                "source": "module_im",
                "additional_sources": (),
                "resources": {},
            },
        }

    def protected_resources(self):
        return frozenset()

    def additional_capability_sources(self):
        return {}
