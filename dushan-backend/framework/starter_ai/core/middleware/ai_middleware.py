from abc import ABC, abstractmethod
from typing import ClassVar

from framework.starter_ai.model.step import Step


class AiMiddleware(ABC):
    order: ClassVar[int]

    @abstractmethod
    async def before_model(self, step: Step) -> None: ...
