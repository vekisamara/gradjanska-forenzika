"""Isolated, opt-in adapter for the public RHMZRS automatic-station feed."""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
import math
import os
import sqlite3
import stat
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .adapter import AcquisitionPlan, SourceError, SourceResponse

SOURCE_ID = "rhmzrs-automatic-meteorology"
FEED_URL = "https://www.rhmzrs.com/data/feeds/meteo/meteo.json"
PAGE_URL = "https://www.rhmzrs.com/page/meteorologija-aktuelni-podaci"
ADAPTER_VERSION = "0.1.0"
DEFAULT_STATION_ID = "0000051115"
MAX_RESPONSE_BYTES = 8_000_000

FIELD_MAP = {
    "temperature_air": ("Температура Ваздуха", "°C", "CONFIRMED", "measurement_height_and_exposure"),
    "relative_humidity": ("Влажност Ваздуха", "%", "CONFIRMED", "sensor_location_and_sampling"),
    "pressure": ("Притисак", "hPa", "CONFIRMED", "station_vs_sea_level_reference"),
    "wind_speed": ("Брзина Вјетра", "m/s", "CONFIRMED", "height_and_averaging_period"),
    "wind_direction": ("Смјер Вјетра", None, "UNCONFIRMED", "direction_convention_and_averaging"),
    "wind_gust_max": ("Максимални удар Вјетра", "m/s", "CONFIRMED", "gust_averaging_period"),
    "precipitation": ("Падавине", "mm", "CONFIRMED", "24_hour_period"),
}

DEFAULT_ACQUISITION_PLAN = AcquisitionPlan(
    source_id=SOURCE_ID,
    interval_seconds=900,
    max_calls_per_day=96,
    max_points_per_day=96,
    points_per_call_ceiling=1,
    sensor_ids=(DEFAULT_STATION_ID,),
    fields=tuple(FIELD_MAP),
)


@dataclass(frozen=True)
class Measurement:
    field: str
    source_field: str
    raw_value: object
    numeric_value: float | None
    unit: str | None
    unit_status: str
    semantic_status: str
    missing_status: str | None


@dataclass(frozen=True)
class RHMZRSObservation:
    source_id: str
    station_id: str
    station_name_raw: str | None
    source_time_raw: str
    source_time_naive: str | None
    source_time_utc: str | None
    latitude: float | None
    longitude: float | None
    elevation_m: float | None
    measurements: tuple[Measurement, ...]
    raw_record_json: str
    revision_sha256: str
    quality_flags: tuple[str, ...]

    @property
    def revision_key(self) -> tuple[str, str, str]:
        return (self.station_id, self.source_time_raw, self.revision_sha256)


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _time_fields(value: object) -> tuple[str | None, str | None, str | None]:
    if not isinstance(value, str) or not value:
        return None, None, None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value, None, None
    if parsed.tzinfo is None:
        return value, parsed.isoformat(timespec="seconds"), None
    return value, None, parsed.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def _measurement(field: str, raw: object) -> Measurement:
    source_field, unit, unit_status, semantic_status = FIELD_MAP[field]
    value = _finite_number(raw)
    missing = None
    if raw == "*":
        missing = "NOT_MEASURED"
    elif raw == "-":
        missing = "NO_DATA"
    elif raw is None:
        missing = "MISSING_OR_NULL"
    elif value is None:
        missing = "INVALID_OR_UNRECOGNIZED"
    return Measurement(field, source_field, raw, value, unit, unit_status, semantic_status, missing)


class RHMZRSRequestGate:
    """Persistent source-local interval, UTC-day cap and exponential backoff."""

    def __init__(self, path: Path, *, interval_seconds: int = 900, max_calls_per_day: int = 96):
        if interval_seconds <= 0 or max_calls_per_day <= 0:
            raise ValueError("positive interval and daily request limit required")
        self.path = Path(path)
        self.interval_seconds = interval_seconds
        self.max_calls_per_day = max_calls_per_day

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=10)
        con.execute("PRAGMA busy_timeout=10000")
        con.execute("CREATE TABLE IF NOT EXISTS request_event(requested_at_utc TEXT PRIMARY KEY, not_before_utc TEXT, failure_streak INTEGER NOT NULL DEFAULT 0)")
        return con

    def reserve(self, now: dt.datetime) -> None:
        now = now.astimezone(dt.timezone.utc)
        stamp = now.isoformat(timespec="seconds")
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        con = self._connect()
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                last = con.execute("SELECT requested_at_utc,not_before_utc FROM request_event ORDER BY requested_at_utc DESC LIMIT 1").fetchone()
                if last:
                    previous = dt.datetime.fromisoformat(last[0])
                    if last[1] and dt.datetime.fromisoformat(last[1]) > now:
                        raise SourceError("RHMZRS source-local backoff is active")
                    wait = self.interval_seconds - (now - previous).total_seconds()
                    if wait > 0:
                        raise SourceError(f"RHMZRS minimum request interval has not elapsed; retry_after_seconds={math.ceil(wait)}")
                count = con.execute("SELECT count(*) FROM request_event WHERE requested_at_utc>=?", (day_start,)).fetchone()[0]
                if count >= self.max_calls_per_day:
                    raise SourceError("RHMZRS UTC-day request limit reached")
                con.execute("INSERT INTO request_event(requested_at_utc) VALUES(?)", (stamp,))
        finally:
            con.close()

    def succeeded(self) -> None:
        con = self._connect()
        try:
            with con:
                con.execute("UPDATE request_event SET not_before_utc=NULL,failure_streak=0 WHERE requested_at_utc=(SELECT max(requested_at_utc) FROM request_event)")
        finally:
            con.close()

    def failed(self, now: dt.datetime, retry_after_seconds: int | None = None) -> int:
        now = now.astimezone(dt.timezone.utc)
        con = self._connect()
        try:
            with con:
                row = con.execute("SELECT failure_streak FROM request_event WHERE requested_at_utc=(SELECT max(requested_at_utc) FROM request_event)").fetchone()
                streak = min((row[0] if row else 0) + 1, 8)
                exponential = min(30 * (2 ** (streak - 1)), 3600)
                delay = max(exponential, retry_after_seconds or 0)
                until = (now + dt.timedelta(seconds=delay)).isoformat(timespec="seconds")
                con.execute("UPDATE request_event SET not_before_utc=?,failure_streak=? WHERE requested_at_utc=(SELECT max(requested_at_utc) FROM request_event)", (until, streak))
                return delay
        finally:
            con.close()


class RHMZRSAdapter:
    source_id = SOURCE_ID

    def __init__(self, gate: RHMZRSRequestGate, *, station_ids: Sequence[str] = (DEFAULT_STATION_ID,),
                 live_authorized: bool = False, opener: Callable = urllib.request.urlopen,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)):
        if not station_ids or len(set(station_ids)) != len(station_ids):
            raise ValueError("station IDs must be a non-empty unique sequence")
        self.gate = gate
        self.station_ids = frozenset(str(item) for item in station_ids)
        self.live_authorized = live_authorized
        self.opener = opener
        self.clock = clock

    def fetch(self, plan: AcquisitionPlan) -> SourceResponse:
        if plan.source_id != self.source_id:
            raise SourceError("RHMZRS adapter received a plan for another source")
        if plan.interval_seconds != self.gate.interval_seconds or plan.max_calls_per_day != self.gate.max_calls_per_day:
            raise SourceError("RHMZRS plan and persistent request gate limits do not match")
        if frozenset(plan.sensor_ids) != self.station_ids:
            raise SourceError("RHMZRS plan station IDs do not match the adapter selection")
        if not self.live_authorized:
            raise SourceError("live RHMZRS access is disabled pending explicit owner authorization")
        requested = self.clock().astimezone(dt.timezone.utc)
        self.gate.reserve(requested)
        acquisition_id = str(uuid.uuid4())
        # The public page itself appends a millisecond cache-buster to this feed.
        request_url = f"{FEED_URL}?t={int(requested.timestamp() * 1000)}"
        request = urllib.request.Request(request_url, headers={
            "Accept": "application/json",
            "User-Agent": "CFI-AQM-RHMZRS/0.1 (independent meteorological reference; read-only)",
        })
        try:
            with self.opener(request, timeout=20) as response:
                body = response.read()
                completed = self.clock().astimezone(dt.timezone.utc)
                status = int(getattr(response, "status", 200))
                if len(body) > MAX_RESPONSE_BYTES:
                    self.gate.failed(completed)
                    return SourceResponse(self.source_id, request_url, requested.isoformat(timespec="seconds"),
                        completed.isoformat(timespec="seconds"), status, response.headers.get("Content-Type"), body,
                        "response_too_large", "complete response exceeds configured safety ceiling",
                        acquisition_id=acquisition_id)
                if status == 200:
                    self.gate.succeeded()
                else:
                    self.gate.failed(completed)
                return SourceResponse(self.source_id, request_url, requested.isoformat(timespec="seconds"),
                    completed.isoformat(timespec="seconds"), status, response.headers.get("Content-Type"), body,
                    error_kind=None if status == 200 else "http_failure",
                    error_detail=None if status == 200 else f"http_status:{status}",
                    acquisition_id=acquisition_id)
        except urllib.error.HTTPError as exc:
            body = exc.read()
            completed = self.clock().astimezone(dt.timezone.utc)
            retry = self._retry_after(exc.headers.get("Retry-After"), completed)
            delay = self.gate.failed(completed, retry)
            return SourceResponse(self.source_id, request_url, requested.isoformat(timespec="seconds"),
                completed.isoformat(timespec="seconds"), exc.code, exc.headers.get("Content-Type"), body,
                "rate_limited" if exc.code == 429 else "http_failure", f"http_status:{exc.code}", delay,
                acquisition_id)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            completed = self.clock().astimezone(dt.timezone.utc)
            delay = self.gate.failed(completed)
            return SourceResponse(self.source_id, request_url, requested.isoformat(timespec="seconds"),
                completed.isoformat(timespec="seconds"), None, None, b"", "temporary_transport_failure",
                type(exc).__name__, delay, acquisition_id)

    @staticmethod
    def _retry_after(value: str | None, now: dt.datetime) -> int | None:
        if not value:
            return None
        try:
            return max(0, int(value.strip()))
        except (ValueError, AttributeError):
            try:
                when = email.utils.parsedate_to_datetime(value)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=dt.timezone.utc)
                return max(0, math.ceil((when - now).total_seconds()))
            except (TypeError, ValueError, OverflowError):
                return None

    def parse(self, response: SourceResponse) -> Sequence[RHMZRSObservation]:
        if response.source_id != self.source_id:
            raise SourceError("cannot parse a response from another source")
        if response.http_status != 200:
            raise SourceError(response.error_kind or "RHMZRS response is not HTTP 200")
        try:
            payload = json.loads(response.raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SourceError("RHMZRS response is not valid JSON") from exc
        if not isinstance(payload, list):
            raise SourceError("RHMZRS response root must be an array")
        records: list[RHMZRSObservation] = []
        seen: set[tuple[str, str, str]] = set()
        for row in payload:
            if not isinstance(row, dict):
                raise SourceError("RHMZRS feed contains a non-object station row")
            station_id = row.get("station_id")
            if station_id not in self.station_ids:
                continue
            source_time_raw, source_time_naive, source_time_utc = _time_fields(row.get("Вријеме"))
            if source_time_raw is None:
                raise SourceError("selected station row has no source timestamp string")
            latitude, longitude = _finite_number(row.get("Lat")), _finite_number(row.get("Lon"))
            flags: list[str] = []
            if source_time_utc is None:
                flags.append("source_timestamp_timezone_unresolved")
            if latitude is None or longitude is None:
                flags.append("station_coordinates_missing_or_invalid")
            if row.get("station_id") == DEFAULT_STATION_ID and row.get("Станица") != "Бања Лука":
                flags.append("station_name_changed_from_reviewed_value")
            raw_record_json = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            revision = hashlib.sha256(raw_record_json.encode("utf-8")).hexdigest()
            key = (str(station_id), source_time_raw, revision)
            if key in seen:
                continue
            seen.add(key)
            measurements = tuple(_measurement(field, row.get(source_field))
                for field, (source_field, _unit, _unit_status, _semantics) in FIELD_MAP.items())
            for metric in measurements:
                if metric.missing_status == "INVALID_OR_UNRECOGNIZED":
                    flags.append(f"invalid_value:{metric.field}")
            records.append(RHMZRSObservation(
                self.source_id, str(station_id), row.get("Станица") if isinstance(row.get("Станица"), str) else None,
                source_time_raw, source_time_naive, source_time_utc, latitude, longitude, None,
                measurements, raw_record_json, revision, tuple(flags)))
        return records


def write_raw_blob(raw_root: Path, raw_body: bytes) -> tuple[Path, str]:
    """Durably publish exact response bytes by SHA-256 without replacing blobs."""
    raw_root = Path(raw_root)
    digest = hashlib.sha256(raw_body).hexdigest()
    directory = raw_root / digest[:2]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{digest}.json"
    def verify_existing() -> None:
        try:
            existing_fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError as exc:
            raise SourceError("existing RHMZRS RAW path cannot be safely opened") from exc
        try:
            info = os.fstat(existing_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise SourceError("existing RHMZRS RAW blob is not a single-link regular file")
            parts = []
            while True:
                chunk = os.read(existing_fd, 1024 * 1024)
                if not chunk:
                    break
                parts.append(chunk)
            if b"".join(parts) != raw_body:
                raise SourceError("existing RHMZRS RAW blob failed content-address verification")
        finally:
            os.close(existing_fd)

    if target.exists():
        verify_existing()
        return target, digest
    temporary = directory / f".{digest}.{os.urandom(8).hex()}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(raw_body)
        while view:
            size = os.write(fd, view)
            if size <= 0:
                raise OSError("short RHMZRS RAW write")
            view = view[size:]
        os.fsync(fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SourceError("RHMZRS RAW temporary is not a single-link regular file")
    finally:
        os.close(fd)
    try:
        os.link(temporary, target, follow_symlinks=False)
    except FileExistsError:
        verify_existing()
    temporary.unlink(missing_ok=True)
    dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    return target, digest


def provenance_record(response: SourceResponse, raw_path: str) -> dict[str, object]:
    return {
        "source_id": response.source_id,
        "adapter_version": ADAPTER_VERSION,
        "acquisition_id": response.acquisition_id,
        "request_url": response.request_url,
        "requested_at_utc": response.requested_at_utc,
        "completed_at_utc": response.completed_at_utc,
        "http_status": response.http_status,
        "content_type": response.content_type,
        "byte_count": response.byte_count,
        "response_sha256": hashlib.sha256(response.raw_body).hexdigest(),
        "raw_path": raw_path,
        "error_kind": response.error_kind,
        "error_detail": response.error_detail,
        "retry_after_seconds": response.retry_after_seconds,
    }
