from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


TOPICS = {
    "url.discovered",
    "url.scheduled",
    "page.fetched",
    "page.render_requested",
    "page.rendered",
    "page.extracted",
    "page.failed",
    "page.index_ready",
}


@dataclass(frozen=True)
class Event:
    topic: str
    payload: dict[str, Any]


class EventBus:
    def __init__(self) -> None:
        self._events: list[Event] = []
        self._subscribers: dict[str, list[Callable[[Event], None]]] = defaultdict(list)

    @property
    def events(self) -> tuple[Event, ...]:
        return tuple(self._events)

    def publish(self, topic: str, payload: dict[str, Any]) -> None:
        if topic not in TOPICS:
            raise ValueError(f"unknown topic: {topic}")
        event = Event(topic=topic, payload=payload)
        self._events.append(event)
        for callback in self._subscribers[topic]:
            callback(event)

    def subscribe(self, topic: str, callback: Callable[[Event], None]) -> None:
        if topic not in TOPICS:
            raise ValueError(f"unknown topic: {topic}")
        self._subscribers[topic].append(callback)

