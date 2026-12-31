"""Small provider-neutral acquisition contract for independently run sources."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence, TypeVar

TRecord = TypeVar("TRecord")


@dataclass(frozen=True)
class AcquisitionPlan:
    source_id: str
    interval_seconds: int
    max_calls_per_day: int
    max_points_per_day: int
    points_per_call_ceiling: int
    sensor_ids: tuple[str, ...]
    fields: tuple[str, ...]
    modified_since: int | None = None

    def __post_init__(self) -> None:
        if not self.source_id or self.interval_seconds <= 0:
            raise ValueError("source_id and a positive interval are required")
        if self.max_calls_per_day <= 0 or self.max_points_per_day <= 0:
            raise ValueError("daily request and points limits must be positive")
        if self.points_per_call_ceiling <= 0:
            raise ValueError("points_per_call_ceiling must be a positive owner-set bound")
        if self.points_per_call_ceiling > self.max_points_per_day:
            raise ValueError("one request ceiling exceeds the daily point limit")
        if self.modified_since is not None and self.modified_since < 0:
            raise ValueError("modified_since must be a non-negative Unix timestamp")
        if len(set(self.sensor_ids)) != len(self.sensor_ids):
            raise ValueError("sensor_ids must not contain duplicates")
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("fields must not contain duplicates")
        if any(not isinstance(field, str) or not field for field in self.fields):
            raise ValueError("fields must contain non-empty strings")


@dataclass(frozen=True)
class SourceResponse:
    source_id: str
    request_url: str
    requested_at_utc: str
    completed_at_utc: str
    http_status: int | None
    content_type: str | None
    raw_body: bytes
    error_kind: str | None = None
    error_detail: str | None = None
    retry_after_seconds: int | None = None
    acquisition_id: str | None = None
    budget_reservation_id: int | None = None
    points_ceiling: int | None = None

    @property
    def byte_count(self) -> int:
        return len(self.raw_body)


class SourceError(RuntimeError):
    """A provider-independent, non-secret adapter failure."""


class SourceAdapter(Protocol[TRecord]):
    source_id: str

    def fetch(self, plan: AcquisitionPlan) -> SourceResponse: ...

    def parse(self, response: SourceResponse) -> Sequence[TRecord]: ...
