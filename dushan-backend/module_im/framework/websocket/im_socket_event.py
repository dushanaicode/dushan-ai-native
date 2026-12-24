from framework.starter_websocket.public import EventDefinition, socket_event
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import ImRealtimeProjection
from module_im.framework.websocket.im_socket_audience import IM_POLICY


@socket_event(
    EventDefinition(
        audience="im",
        type="im-message",
        payload=ImRealtimePayload,
        policy=IM_POLICY,
        projector=ImRealtimeProjection,
    )
)
class ImSocketEvent:
    """只下发已提交水位，不携带消息内容。"""
