from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityService
from module_im.service.desk.dispatch import ServiceDispatch
from module_system.spi.permission.authorization_change_provider import AuthorizationChangeProvider


@service(interface=AuthorizationChangeProvider)
class ImAuthorizationChange(AuthorizationChangeProvider):
    execution: SecurityService = Inject()
    dispatch: ServiceDispatch = Inject()

    async def authorization_changed(self) -> None:
        await self.execution.run_workload(
            "module_im", self.dispatch.recover, capability="im.service.dispatch"
        )
