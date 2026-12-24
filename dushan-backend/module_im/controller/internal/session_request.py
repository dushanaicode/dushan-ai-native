from typing import Literal

from module_im.controller.internal.reference_request import ReferenceRequest


class SessionRequest(ReferenceRequest):
    op: Literal["session", "refresh"]
