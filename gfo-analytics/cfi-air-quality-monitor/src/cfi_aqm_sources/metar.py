"""Isolated AviationWeather.gov METAR adapter (live access is opt-in)."""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
import math
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .adapter import AcquisitionPlan, SourceError, SourceResponse
from .purpleair import write_raw_blob

SOURCE_ID = "aviationweather-metar"
API_URL = "https://aviationweather.gov/api/data/metar"
ADAPTER_VERSION = "0.1.0"
DEFAULT_STATION = "LQBK"
DEFAULT_FIELDS = ("temp", "dewp", "wspd", "wdir", "altim", "obsTime", "rawOb")
MAX_RESULTS = 400


@dataclass(frozen=True)
class MetarObservation:
    source_id: str
    station_id: str
    source_time_raw: int
    source_time_utc: str
    report_time_raw: str | None
    receipt_time_raw: str | None
    raw_report: str
    report_sha256: str
    temperature_c: float | None
    dewpoint_c: float | None
    relative_humidity_percent: float | None
    wind_speed_knots: float | None
    wind_gust_knots: float | None
    wind_direction_raw: object
    wind_direction_deg_from_true_north: float | None
    altimeter_setting_raw: float | None
    altimeter_setting_unit: str | None
    latitude: float | None
    longitude: float | None
    elevation_m: float | None
    quality_flags: tuple[str, ...]

    @property
    def dedup_key(self) -> tuple[str, int, str]:
        # Identical repeated reports collapse; corrected reports at the same
        # observation time remain distinct evidence revisions.
        return (self.station_id, self.source_time_raw, self.report_sha256)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _source_utc(value: object) -> tuple[int, str] | None:
    number = _number(value)
    if number is None or number < 0:
        return None
    epoch = int(number)
    stamp = dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).isoformat(timespec="seconds")
    return epoch, stamp


def relative_humidity_from_temperature_dewpoint(temperature_c: float, dewpoint_c: float) -> float:
    """Magnus approximation over liquid water; derived, never source-reported."""
    a, b = 17.625, 243.04
    return 100.0 * math.exp((a * dewpoint_c / (b + dewpoint_c)) - (a * temperature_c / (b + temperature_c)))


def _pressure_unit(raw_report: str) -> str | None:
    if re.search(r"\bQ\d{4}\b", raw_report):
        return "hPa"
    if re.search(r"\bA\d{4}\b", raw_report):
        return "inHg"
    return None


class MetarRequestGate:
    """Small persistent source-local request interval/daily cap/backoff gate."""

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
        con.execute("CREATE TABLE IF NOT EXISTS metar_request(source_id TEXT NOT NULL, requested_at_utc TEXT NOT NULL, not_before_utc TEXT, PRIMARY KEY(source_id, requested_at_utc))")
        return con

    def reserve(self, now: dt.datetime) -> None:
        now = now.astimezone(dt.timezone.utc)
        con = self._connect()
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                previous = con.execute("SELECT requested_at_utc,not_before_utc FROM metar_request WHERE source_id=? ORDER BY requested_at_utc DESC LIMIT 1", (SOURCE_ID,)).fetchone()
                if previous:
                    last = dt.datetime.fromisoformat(previous[0])
                    if previous[1] and dt.datetime.fromisoformat(previous[1]) > now:
                        raise SourceError("METAR source-local backoff is active")
                    if (now - last).total_seconds() < self.interval_seconds:
                        raise SourceError("METAR minimum request interval has not elapsed")
                day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
                calls = con.execute("SELECT count(*) FROM metar_request WHERE source_id=? AND requested_at_utc>=?", (SOURCE_ID, day_start)).fetchone()[0]
                if calls >= self.max_calls_per_day:
                    raise SourceError("METAR daily request limit reached")
                con.execute("INSERT INTO metar_request(source_id,requested_at_utc) VALUES(?,?)", (SOURCE_ID, now.isoformat(timespec="seconds")))
        finally:
            con.close()

    def backoff_after_failure(self, now: dt.datetime, delay_seconds: int) -> None:
        now = now.astimezone(dt.timezone.utc)
        until = (now + dt.timedelta(seconds=max(1, delay_seconds))).isoformat(timespec="seconds")
        con = self._connect()
        try:
            con.execute("UPDATE metar_request SET not_before_utc=? WHERE source_id=? AND requested_at_utc=(SELECT max(requested_at_utc) FROM metar_request WHERE source_id=?)", (until, SOURCE_ID, SOURCE_ID))
            con.commit()
        finally:
            con.close()


class MetarAdapter:
    source_id = SOURCE_ID

    def __init__(self, gate: MetarRequestGate, *, live_authorized: bool = False,
                 opener: Callable = urllib.request.urlopen,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 hours: int = 2):
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(float(hours)) or not float(hours).is_integer():
            raise ValueError("METAR history window must be an integer from 1 through 720 hours")
        hours = int(hours)
        if not 1 <= hours <= 720:
            raise ValueError("METAR history window must be an integer from 1 through 720 hours")
        self.gate = gate
        self.live_authorized = live_authorized
        self.opener = opener
        self.clock = clock
        self.hours = hours

    def _url(self, plan: AcquisitionPlan) -> str:
        if plan.source_id != self.source_id:
            raise SourceError("METAR adapter received a plan for another source")
        stations = tuple(station.upper() for station in plan.sensor_ids)
        if not stations or any(len(station) != 4 or not station.isalnum() for station in stations):
            raise SourceError("METAR station IDs must be four-character ICAO identifiers")
        if len(stations) != len(set(stations)):
            raise SourceError("duplicate METAR station IDs are not allowed")
        query = urllib.parse.urlencode({"ids": ",".join(stations), "format": "json", "hours": str(self.hours)})
        return f"{API_URL}?{query}"

    def fetch(self, plan: AcquisitionPlan) -> SourceResponse:
        if not self.live_authorized:
            raise SourceError("live METAR access is disabled pending explicit owner authorization")
        url = self._url(plan)
        requested = self.clock().astimezone(dt.timezone.utc)
        self.gate.reserve(requested)
        acquisition_id = str(uuid.uuid4())
        request = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "CFI-AQM-METAR/0.1 (independent reference prototype; public repository contact)",
        })
        try:
            with self.opener(request, timeout=20) as response:
                body = response.read()
                completed = self.clock().astimezone(dt.timezone.utc)
                status = int(getattr(response, "status", 200))
                if len(body) > 2_000_000:
                    raise SourceError("METAR response exceeds 2 MB safety limit")
                return SourceResponse(self.source_id, url, requested.isoformat(timespec="seconds"),
                                      completed.isoformat(timespec="seconds"), status,
                                      response.headers.get("Content-Type"), body,
                                      acquisition_id=acquisition_id)
        except urllib.error.HTTPError as exc:
            body = exc.read(2_000_001)
            completed = self.clock().astimezone(dt.timezone.utc)
            retry = self._retry_after(exc.headers.get("Retry-After"), completed)
            delay = max(retry or 0, 60 if exc.code == 429 else 30)
            self.gate.backoff_after_failure(completed, delay)
            return SourceResponse(self.source_id, url, requested.isoformat(timespec="seconds"),
                                  completed.isoformat(timespec="seconds"), exc.code,
                                  exc.headers.get("Content-Type"), body,
                                  error_kind="rate_limited" if exc.code == 429 else "http_failure",
                                  error_detail=f"http_status:{exc.code}", retry_after_seconds=delay,
                                  acquisition_id=acquisition_id)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            completed = self.clock().astimezone(dt.timezone.utc)
            self.gate.backoff_after_failure(completed, 30)
            return SourceResponse(self.source_id, url, requested.isoformat(timespec="seconds"),
                                  completed.isoformat(timespec="seconds"), None, None, b"",
                                  error_kind="temporary_transport_failure",
                                  error_detail=type(exc).__name__, retry_after_seconds=30,
                                  acquisition_id=acquisition_id)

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

    def parse(self, response: SourceResponse) -> Sequence[MetarObservation]:
        if response.source_id != self.source_id:
            raise SourceError("cannot parse a response from another source")
        if response.http_status != 200:
            raise SourceError(response.error_kind or "METAR response is not HTTP 200")
        try:
            payload = json.loads(response.raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SourceError("METAR response is not valid JSON") from exc
        if not isinstance(payload, list) or len(payload) > MAX_RESULTS:
            raise SourceError("METAR response must be an array of at most 400 entries")
        records = []
        seen: set[tuple[str, int, str]] = set()
        for item in payload:
            if not isinstance(item, dict):
                raise SourceError("METAR array contains a non-object record")
            station = item.get("icaoId")
            raw = item.get("rawOb")
            stamp = _source_utc(item.get("obsTime"))
            if not isinstance(station, str) or len(station) != 4 or not isinstance(raw, str) or stamp is None:
                raise SourceError("METAR record lacks station ID, raw report, or valid UTC observation time")
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            key = (station, stamp[0], digest)
            if key in seen:
                continue
            seen.add(key)
            temp, dew = _number(item.get("temp")), _number(item.get("dewp"))
            flags = []
            if temp is None:
                flags.append("temperature_missing")
            if dew is None:
                flags.append("dewpoint_missing")
            if isinstance(item.get("wdir"), str) and item["wdir"].upper() == "VRB":
                flags.append("wind_direction_variable")
            rh = relative_humidity_from_temperature_dewpoint(temp, dew) if temp is not None and dew is not None else None
            if rh is not None:
                rh = min(100.0, max(0.0, rh))
                flags.append("relative_humidity_derived_magnus_17_625_243_04")
            if " COR " in f" {raw} ":
                flags.append("corrected_report_revision")
            if " AUTO " in f" {raw} ":
                flags.append("automated_report_flagged_by_source")
            else:
                flags.append("station_automation_status_not_inferred")
            records.append(MetarObservation(
                self.source_id, station.upper(), stamp[0], stamp[1],
                item.get("reportTime") if isinstance(item.get("reportTime"), str) else None,
                item.get("receiptTime") if isinstance(item.get("receiptTime"), str) else None,
                raw, digest, temp, dew, rh, _number(item.get("wspd")), _number(item.get("wgst")), item.get("wdir"),
                _number(item.get("wdir")),
                _number(item.get("altim")), _pressure_unit(raw), _number(item.get("lat")),
                _number(item.get("lon")), _number(item.get("elev")), tuple(flags)))
        return records


def archive_response(raw_root: Path, response: SourceResponse, plan: AcquisitionPlan) -> dict[str, object]:
    """Archive exact HTTP response bytes, including an empty body, and return provenance."""
    raw_root = Path(raw_root)
    if response.source_id != SOURCE_ID:
        raise SourceError("response belongs to another source")
    raw_path, digest = (write_raw_blob(raw_root, response.raw_body)
                        if response.http_status is not None else (None, None))
    return {
        "acquisition_id": response.acquisition_id,
        "adapter_version": ADAPTER_VERSION,
        "source_id": response.source_id,
        "request_url": response.request_url,
        "requested_at_utc": response.requested_at_utc,
        "completed_at_utc": response.completed_at_utc,
        "http_status": response.http_status,
        "content_type": response.content_type,
        "byte_count": response.byte_count,
        "sha256": digest,
        "raw_path": str(raw_path.relative_to(raw_root)) if raw_path else None,
        "station_ids": list(plan.sensor_ids),
        "fields": list(plan.fields),
    }
