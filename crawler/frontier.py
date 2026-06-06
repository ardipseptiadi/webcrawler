from __future__ import annotations

import heapq
import time
from collections import defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from crawler.models import URLRecord, URLState
from crawler.url import URLValidationError, normalize_url


@dataclass(order=True)
class _QueueItem:
    ready_at: float
    priority: int
    sequence: int
    url: str = field(compare=False)


@dataclass
class HostBudget:
    min_delay_seconds: float = 1.0
    max_concurrency: int = 1
    in_flight: int = 0
    next_ready_at: float = 0.0


class URLFrontier:
    def __init__(self, default_delay_seconds: float = 1.0, max_depth: int = 2) -> None:
        self.default_delay_seconds = default_delay_seconds
        self.max_depth = max_depth
        self._records: dict[str, URLRecord] = {}
        self._queue: list[_QueueItem] = []
        self._sequence = 0
        self._host_budgets: dict[str, HostBudget] = defaultdict(lambda: HostBudget(default_delay_seconds))

    def set_host_delay(self, host: str, delay_seconds: float | None) -> None:
        if delay_seconds is not None:
            self._host_budgets[host].min_delay_seconds = max(delay_seconds, self.default_delay_seconds)

    def add(self, url: str, *, base_url: str | None = None, depth: int = 0, priority: int = 0, parent_url: str | None = None) -> URLRecord | None:
        if depth > self.max_depth:
            return None
        try:
            normalized = normalize_url(url, base_url=base_url)
        except URLValidationError:
            return None

        existing = self._records.get(normalized.value)
        if existing:
            return existing

        record = URLRecord(
            url=url,
            normalized_url=normalized.value,
            depth=depth,
            priority=priority,
            parent_url=parent_url,
            state=URLState.QUEUED,
        )
        self._records[normalized.value] = record
        self._enqueue(record)
        return record

    def next(self, now: float | None = None) -> URLRecord | None:
        now = time.time() if now is None else now
        skipped: list[_QueueItem] = []
        selected: _QueueItem | None = None

        while self._queue:
            item = heapq.heappop(self._queue)
            if item.ready_at > now:
                skipped.append(item)
                break
            host = urlsplit(item.url).hostname or ""
            budget = self._host_budgets[host]
            if budget.in_flight >= budget.max_concurrency or budget.next_ready_at > now:
                skipped.append(_QueueItem(max(item.ready_at, budget.next_ready_at), item.priority, item.sequence, item.url))
                continue
            selected = item
            break

        for item in skipped:
            heapq.heappush(self._queue, item)

        if selected is None:
            return None

        record = self._records[selected.url]
        host = urlsplit(record.normalized_url).hostname or ""
        self._host_budgets[host].in_flight += 1
        updated = _replace_record(record, state=URLState.FETCHING)
        self._records[record.normalized_url] = updated
        return updated

    def complete(self, record: URLRecord) -> None:
        host = urlsplit(record.normalized_url).hostname or ""
        budget = self._host_budgets[host]
        budget.in_flight = max(0, budget.in_flight - 1)
        budget.next_ready_at = time.time() + budget.min_delay_seconds

    def update_state(self, url: str, state: URLState) -> None:
        record = self._records.get(url)
        if record:
            self._records[url] = _replace_record(record, state=state)

    def retry(self, record: URLRecord, delay_seconds: float) -> URLRecord:
        updated = _replace_record(
            record,
            state=URLState.RETRY_SCHEDULED,
            attempts=record.attempts + 1,
            next_fetch_at=time.time() + delay_seconds,
        )
        self._records[record.normalized_url] = updated
        self._enqueue(updated)
        return updated

    def __len__(self) -> int:
        return len(self._queue)

    @property
    def records(self) -> tuple[URLRecord, ...]:
        return tuple(self._records.values())

    def _enqueue(self, record: URLRecord) -> None:
        self._sequence += 1
        heapq.heappush(
            self._queue,
            _QueueItem(record.next_fetch_at, -record.priority, self._sequence, record.normalized_url),
        )


def _replace_record(record: URLRecord, **changes: object) -> URLRecord:
    data = record.__dict__.copy()
    data.update(changes)
    return URLRecord(**data)

