from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any, Callable


LOGGER = logging.getLogger("health_easy.events")
EventHandler = Callable[[dict[str, Any]], None]


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> Callable[[], None]:
        if not event_name:
            raise ValueError("Event name must not be empty.")
        with self._lock:
            self._handlers[event_name].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                handlers = self._handlers.get(event_name)
                if handlers is None:
                    return
                try:
                    handlers.remove(handler)
                except ValueError:
                    return
                if not handlers:
                    self._handlers.pop(event_name, None)

        return unsubscribe

    def emit(self, event_name: str, **data: Any) -> None:
        with self._lock:
            handlers = tuple(self._handlers.get(event_name, ()))
        event = {"type": event_name, **data}
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                LOGGER.exception("Event handler failed for %s.", event_name)


event_bus = EventBus()
