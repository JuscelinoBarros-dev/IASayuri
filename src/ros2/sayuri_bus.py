from collections import defaultdict
from typing import Callable


class LocalTopicBus:
    """Barramento leve em memoria com assinatura por topico; pode ser ligado a nos ROS2."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[object], None]]] = defaultdict(list)

    def subscribe(self, topic: str, callback: Callable[[object], None]) -> None:
        self._subscribers[topic].append(callback)

    def publish(self, topic: str, payload: object) -> None:
        for cb in list(self._subscribers[topic]):
            cb(payload)
