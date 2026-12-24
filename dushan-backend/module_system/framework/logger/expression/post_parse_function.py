from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.service.dept.post_service import PostService


@service
class PostParseFunction:
    NAME = "get_post_by_id"
    delegate: PostService = Inject()

    async def apply(self, value):
        if value is None:
            return ""
        post_id = int(value)
        item = await self.delegate.get_post(post_id)
        return f"未知岗位({post_id})" if item is None else item.name
