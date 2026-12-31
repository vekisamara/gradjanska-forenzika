"""PurpleAir Get Sensors Data prototype with live requests disabled by default."""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
import math
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .adapter import AcquisitionPlan, SourceError, SourceResponse

SOURCE_ID = "purpleair"
API_URL = "https://api.purpleair.com/v1/sensors"
ADAPTER_VERSION = "0.1.0"
DEFAULT_FIELDS = (
    "sensor_index", "name", "latitude", "longitude", "location_type", "last_seen",
    "pm1.0_atm_a", "pm1.0_atm_b", "pm2.5_atm_a", "pm2.5_atm_b",
    "pm2.5_cf_1_a", "pm2.5_cf_1_b", "pm2.5_alt_a", "pm2.5_alt_b",
    "pm10.0_atm_a", "pm10.0_atm_b", "temperature", "humidity", "pressure",
    "channel_flags", "confidence",
)


@dataclass(frozen=True)
class Observation:
    source_id: str
    sensor_id: str
    sensor_name: str | None
    latitude: float | None
    longitude: float | None
    location_type_raw: object
    indoor_outdoor: str
    source_time_raw: object
    source_time_utc: str | None
    field: str
    channel: str | None
    raw_value: object
    numeric_value: float | None
    unit: str | None
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class SensorRecord:
    source_id: str
    sensor_id: str
    sensor_name: str | None
    latitude: float | None
    longitude: float | None
    location_type_raw: object
    indoor_outdoor: str
    source_time_raw: object
    source_time_utc: str | None
    fields: tuple[tuple[str, object], ...]
    quality_flags: tuple[str, ...]


class BudgetExceeded(SourceError):
    def __init__(self, reason: str, retry_after_seconds: int | None = None):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(reason)


class BudgetLedger:
    """Separate, persistent per-source request/point guard for prototype runs.

    `points_per_call_ceiling` must be copied from the current PurpleAir billing
    portal after estimating the exact fields and sensor count. Reservations are
    not refunded after network failures because the provider may have received
    the request.
    """

    def __init__(self, path: Path, plan: AcquisitionPlan):
        self.path = Path(path)
        self.plan = plan

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=10)
        con.execute("PRAGMA busy_timeout=10000")
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS request_reservation(
              reservation_id INTEGER PRIMARY KEY,
              source_id TEXT NOT NULL,
              day_utc TEXT NOT NULL,
              requested_at_utc TEXT NOT NULL,
              points_reserved INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS request_reservation_source_day
              ON request_reservation(source_id,day_utc);
            CREATE TABLE IF NOT EXISTS source_gate(
              source_id TEXT PRIMARY KEY,
              not_before_utc TEXT,
              failure_streak INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        return con

    @contextmanager
    def _transaction(self):
        con = self._connect()
        try:
            with con:
                yield con
        finally:
            con.close()

    def reserve(self, now: dt.datetime) -> int:
        now = now.astimezone(dt.timezone.utc)
        stamp = now.isoformat(timespec="seconds")
        day = now.date().isoformat()
        with self._transaction() as con:
            con.execute("BEGIN IMMEDIATE")
            gate = con.execute(
                "SELECT not_before_utc FROM source_gate WHERE source_id=?", (self.plan.source_id,)
            ).fetchone()
            if gate and gate[0]:
                not_before = dt.datetime.fromisoformat(gate[0])
                wait = math.ceil((not_before - now).total_seconds())
                if wait > 0:
                    raise BudgetExceeded("source_backoff_active", wait)
            count, points = con.execute(
                "SELECT count(*),coalesce(sum(points_reserved),0) FROM request_reservation "
                "WHERE source_id=? AND day_utc=?", (self.plan.source_id, day)
            ).fetchone()
            if count >= self.plan.max_calls_per_day:
                raise BudgetExceeded("daily_request_limit_reached")
            if points + self.plan.points_per_call_ceiling > self.plan.max_points_per_day:
                raise BudgetExceeded("daily_point_limit_reached")
            last = con.execute(
                "SELECT requested_at_utc FROM request_reservation WHERE source_id=? "
                "ORDER BY reservation_id DESC LIMIT 1", (self.plan.source_id,)
            ).fetchone()
            if last:
                elapsed = (now - dt.datetime.fromisoformat(last[0])).total_seconds()
                if elapsed < self.plan.interval_seconds:
                    raise BudgetExceeded("minimum_interval_not_elapsed", math.ceil(self.plan.interval_seconds - elapsed))
            cursor = con.execute(
                "INSERT INTO request_reservation(source_id,day_utc,requested_at_utc,points_reserved) "
                "VALUES(?,?,?,?)",
                (self.plan.source_id, day, stamp, self.plan.points_per_call_ceiling),
            )
            return int(cursor.lastrowid)

    def succeeded(self) -> None:
        with self._transaction() as con:
            con.execute(
                "INSERT INTO source_gate(source_id,not_before_utc,failure_streak) VALUES(?,NULL,0) "
                "ON CONFLICT(source_id) DO UPDATE SET not_before_utc=NULL,failure_streak=0",
                (self.plan.source_id,),
            )

    def failed(self, now: dt.datetime, retry_after: int | None = None) -> int:
        now = now.astimezone(dt.timezone.utc)
        with self._transaction() as con:
            row = con.execute(
                "SELECT failure_streak FROM source_gate WHERE source_id=?", (self.plan.source_id,)
            ).fetchone()
            streak = min((row[0] if row else 0) + 1, 8)
            backoff = min(30 * (2 ** (streak - 1)), 3600)
            delay = max(backoff, retry_after or 0)
            until = (now + dt.timedelta(seconds=delay)).isoformat(timespec="seconds")
            con.execute(
                "INSERT INTO source_gate(source_id,not_before_utc,failure_streak) VALUES(?,?,?) "
                "ON CONFLICT(source_id) DO UPDATE SET not_before_utc=excluded.not_before_utc,"
                "failure_streak=excluded.failure_streak",
                (self.plan.source_id, until, streak),
            )
            return delay


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso_utc(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def retry_after_seconds(value: str | None, now: dt.datetime) -> int | None:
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


def numeric(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def source_time(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return None


def unit_for(field: str) -> str | None:
    if field.startswith("pm1.0_") or field.startswith("pm2.5_") or field.startswith("pm10.0_"):
        return "µg/m³"
    if field.startswith("temperature"):
        return "°F"
    if field.startswith("humidity"):
        return "% RH"
    if field.startswith("pressure"):
        return None
    return None


class PurpleAirAdapter:
    source_id = SOURCE_ID

    def __init__(
        self,
        api_key: str | None,
        ledger: BudgetLedger,
        *,
        live_authorized: bool = False,
        opener: Callable = urllib.request.urlopen,
        clock: Callable[[], dt.datetime] = utc_now,
    ):
        self.api_key = api_key
        self.ledger = ledger
        self.live_authorized = live_authorized
        self.opener = opener
        self.clock = clock

    @classmethod
    def from_environment(cls, ledger: BudgetLedger, *, live_authorized: bool = False, **kwargs):
        return cls(os.environ.get("PURPLEAIR_API_READ_KEY"), ledger, live_authorized=live_authorized, **kwargs)

    def _request_url(self, plan: AcquisitionPlan) -> str:
        if plan.source_id != self.source_id:
            raise ValueError("PurpleAir adapter received a plan for another source")
        try:
            sensor_ids = tuple(str(int(sensor_id)) for sensor_id in plan.sensor_ids)
        except (ValueError, TypeError) as exc:
            raise ValueError("PurpleAir sensor IDs must be numeric") from exc
        if not sensor_ids or any(int(sensor_id) <= 0 for sensor_id in sensor_ids):
            raise ValueError("at least one positive PurpleAir sensor ID is required")
        params = {"show_only": ",".join(sensor_ids), "fields": ",".join(plan.fields)}
        if plan.modified_since is not None:
            params["modified_since"] = str(plan.modified_since)
        query = urllib.parse.urlencode(params)
        return f"{API_URL}?{query}"

    def fetch(self, plan: AcquisitionPlan) -> SourceResponse:
        if not self.live_authorized:
            raise SourceError("live PurpleAir API access is disabled pending explicit owner authorization")
        if not self.api_key:
            raise SourceError("PURPLEAIR_API_READ_KEY is not configured")
        if plan != self.ledger.plan:
            raise SourceError("request plan does not match the configured budget ledger")
        url = self._request_url(plan)
        requested = self.clock().astimezone(dt.timezone.utc)
        acquisition_id = str(uuid.uuid4())
        reservation_id = self.ledger.reserve(requested)
        request = urllib.request.Request(
            url,
            headers={"X-API-Key": self.api_key, "Accept": "application/json", "User-Agent": "CFI-AQM-PurpleAir/0.1"},
        )
        try:
            with self.opener(request, timeout=20) as response:
                body = response.read()
                status = int(getattr(response, "status", 200))
                headers = response.headers
                completed = self.clock().astimezone(dt.timezone.utc)
                if 200 <= status < 300:
                    self.ledger.succeeded()
                    error_kind = None
                    detail = None
                    retry_after = None
                else:
                    retry_after = retry_after_seconds(headers.get("Retry-After"), completed)
                    delay = self.ledger.failed(completed, retry_after if status == 429 else None)
                    error_kind = "rate_limited" if status == 429 else ("temporary_http_failure" if status >= 500 else "http_failure")
                    detail = f"http_status:{status}; retry_after_seconds:{max(delay, retry_after or 0)}"
                return SourceResponse(
                    source_id=self.source_id,
                    request_url=url,
                    requested_at_utc=iso_utc(requested),
                    completed_at_utc=iso_utc(completed),
                    http_status=status,
                    content_type=headers.get("Content-Type"),
                    raw_body=body,
                    error_kind=error_kind,
                    error_detail=detail,
                    retry_after_seconds=retry_after,
                    acquisition_id=acquisition_id,
                    budget_reservation_id=reservation_id,
                    points_ceiling=plan.points_per_call_ceiling,
                )
        except urllib.error.HTTPError as exc:
            body = exc.read()
            completed = self.clock().astimezone(dt.timezone.utc)
            retry_after = retry_after_seconds(exc.headers.get("Retry-After"), completed)
            delay = self.ledger.failed(completed, retry_after if exc.code == 429 else None)
            return SourceResponse(
                source_id=self.source_id,
                request_url=url,
                requested_at_utc=iso_utc(requested),
                completed_at_utc=iso_utc(completed),
                http_status=exc.code,
                content_type=exc.headers.get("Content-Type"),
                raw_body=body,
                error_kind="rate_limited" if exc.code == 429 else ("temporary_http_failure" if exc.code >= 500 else "http_failure"),
                error_detail=f"http_status:{exc.code}; retry_after_seconds:{max(delay, retry_after or 0)}",
                retry_after_seconds=retry_after,
                acquisition_id=acquisition_id,
                budget_reservation_id=reservation_id,
                points_ceiling=plan.points_per_call_ceiling,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            completed = self.clock().astimezone(dt.timezone.utc)
            delay = self.ledger.failed(completed)
            return SourceResponse(
                source_id=self.source_id,
                request_url=url,
                requested_at_utc=iso_utc(requested),
                completed_at_utc=iso_utc(completed),
                http_status=None,
                content_type=None,
                raw_body=b"",
                error_kind="temporary_transport_failure",
                error_detail=f"{type(exc).__name__}; retry_after_seconds:{delay}",
                retry_after_seconds=delay,
                acquisition_id=acquisition_id,
                budget_reservation_id=reservation_id,
                points_ceiling=plan.points_per_call_ceiling,
            )

    def parse(self, response: SourceResponse) -> Sequence[SensorRecord]:
        if response.source_id != self.source_id:
            raise SourceError("cannot parse a response from a different source")
        if response.http_status is None or not 200 <= response.http_status < 300:
            raise SourceError(response.error_kind or "PurpleAir response is not successful")
        try:
            payload = json.loads(response.raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SourceError("PurpleAir JSON payload is invalid") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("fields"), list) or not isinstance(payload.get("data"), list):
            raise SourceError("PurpleAir payload does not match fields/data columnar response contract")
        fields = payload["fields"]
        if not fields or any(not isinstance(field, str) for field in fields) or len(set(fields)) != len(fields):
            raise SourceError("PurpleAir response fields are invalid or duplicated")
        required = {"sensor_index", "last_seen"}
        if not required <= set(fields):
            raise SourceError("PurpleAir response is missing sensor_index or last_seen")
        records = []
        for row in payload["data"]:
            if not isinstance(row, list) or len(row) != len(fields):
                raise SourceError("PurpleAir data row length does not match fields")
            values = dict(zip(fields, row))
            sensor_id = values.get("sensor_index")
            if isinstance(sensor_id, bool) or not isinstance(sensor_id, (int, str)) or not str(sensor_id).isdigit():
                raise SourceError("PurpleAir sensor_index is invalid")
            location = values.get("location_type")
            location_types = {0: "outdoor", 1: "indoor", "0": "outdoor", "1": "indoor"}
            if isinstance(location, bool) or not isinstance(location, (int, str)):
                indoor_outdoor = "unknown"
            else:
                indoor_outdoor = location_types.get(location, "unknown")
            raw_stamp = values.get("last_seen")
            utc_stamp = source_time(raw_stamp)
            record_flags = []
            if utc_stamp is None:
                record_flags.append("source_timestamp_missing_or_invalid")
            if indoor_outdoor == "unknown":
                record_flags.append("indoor_outdoor_unconfirmed")
            records.append(
                SensorRecord(
                    source_id=self.source_id,
                    sensor_id=str(sensor_id),
                    sensor_name=values.get("name") if isinstance(values.get("name"), str) else None,
                    latitude=numeric(values.get("latitude")),
                    longitude=numeric(values.get("longitude")),
                    location_type_raw=location,
                    indoor_outdoor=indoor_outdoor,
                    source_time_raw=raw_stamp,
                    source_time_utc=utc_stamp,
                    fields=tuple((field, value) for field, value in values.items()),
                    quality_flags=tuple(record_flags),
                )
            )
        return records

    def observations(self, response: SourceResponse) -> Sequence[Observation]:
        result = []
        for record in self.parse(response):
            values = dict(record.fields)
            for field, channel, raw, number, unit, flags in self._observation_fields(record):
                result.append(
                    Observation(
                        source_id=record.source_id,
                        sensor_id=record.sensor_id,
                        sensor_name=record.sensor_name,
                        latitude=record.latitude,
                        longitude=record.longitude,
                        location_type_raw=record.location_type_raw,
                        indoor_outdoor=record.indoor_outdoor,
                        source_time_raw=record.source_time_raw,
                        source_time_utc=record.source_time_utc,
                        field=field,
                        channel=channel,
                        raw_value=raw,
                        numeric_value=number,
                        unit=unit,
                        quality_flags=flags,
                    )
                )
        return result

    @staticmethod
    def _observation_fields(record: SensorRecord):
        for field, raw in record.fields:
            if field in {"sensor_index", "name", "latitude", "longitude", "location_type", "last_seen"}:
                continue
            channel = field[-1:].upper() if field.endswith(("_a", "_b")) else None
            flags = list(record.quality_flags)
            if field.startswith("pm2.5_cf_1_"):
                flags.append("purpleair_cf1_output_unmodified")
            elif field.startswith("pm2.5_atm_"):
                flags.append("purpleair_atm_output_unmodified")
            if field.startswith("pressure"):
                flags.append("unit_unconfirmed")
            yield field, channel, raw, numeric(raw), unit_for(field), tuple(flags)


def write_raw_blob(raw_root: Path, body: bytes) -> tuple[Path, str]:
    """Atomically archive exact response bytes in a content-addressed tree."""
    raw_root = Path(raw_root)
    raw_root.mkdir(parents=True, exist_ok=True)
    if raw_root.is_symlink() or not raw_root.is_dir():
        raise SourceError("PurpleAir RAW root is not a real directory")
    digest = hashlib.sha256(body).hexdigest()
    folder = raw_root / digest[:2]
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise SourceError("PurpleAir RAW shard is not a real directory")
    target = folder / f"{digest}.json"
    try:
        target_stat = target.lstat()
    except FileNotFoundError:
        target_stat = None
    if target_stat is not None:
        if target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise SourceError("existing PurpleAir RAW blob is unsafe or has a digest mismatch")
        return target, digest
    temp = folder / f".{digest}.{uuid.uuid4().hex}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            view = memoryview(body)
            while view:
                count = os.write(fd, view)
                if count <= 0:
                    raise OSError("RAW blob short write made no progress")
                view = view[count:]
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.link(temp, target, follow_symlinks=False)
        except FileExistsError:
            if target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise SourceError("concurrent RAW blob publication has a digest mismatch")
    finally:
        temp.unlink(missing_ok=True)
    if target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise SourceError("PurpleAir RAW post-publication hash validation failed")
    dirfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
    return target, digest


def provenance_record(
    plan: AcquisitionPlan, response: SourceResponse, *, raw_path: str | None
) -> dict[str, object]:
    """Sanitized acquisition metadata; request authentication is never recorded."""
    if not response.acquisition_id:
        raise SourceError("provenance requires the unique acquisition ID from the fetch attempt")
    if response.http_status is not None and not raw_path:
        raise SourceError("an HTTP response must be archived before its provenance record is finalized")
    digest = hashlib.sha256(response.raw_body).hexdigest() if response.http_status is not None else None
    return {
        "acquisition_id": response.acquisition_id,
        "adapter_version": ADAPTER_VERSION,
        "source_id": response.source_id,
        "request_url": response.request_url,
        "request_params": {
            "sensor_ids": list(plan.sensor_ids),
            "fields": list(plan.fields),
            "modified_since": plan.modified_since,
        },
        "requested_at_utc": response.requested_at_utc,
        "completed_at_utc": response.completed_at_utc,
        "http_status": response.http_status,
        "content_type": response.content_type,
        "byte_count": response.byte_count,
        "sha256": digest,
        "raw_path": raw_path,
        "budget_reservation_id": response.budget_reservation_id,
        "points_ceiling": response.points_ceiling,
        "error_kind": response.error_kind,
        "error_detail": response.error_detail,
        "retry_after_seconds": response.retry_after_seconds,
    }
