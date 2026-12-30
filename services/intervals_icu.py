"""Intervals.icu helpers for planned-workout sync."""
from __future__ import annotations

import base64
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Mapping, Sequence
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from config.settings import Settings
from models.plan_events import normalize_intervals_event
from models.sport_lthr import valid_lthr_bpm

DEFAULT_USER_AGENT = "AI-Trainer/1.0 (+https://github.com/rbctmz/ai_trainer)"
MAX_RECONCILIATION_WINDOW_DAYS = 90
WELLNESS_FIELDS = (
    "id",
    "updated",
    "restingHR",
    "hrv",
    "hrvSDNN",
    "sleepSecs",
    "sleepScore",
    "sleepQuality",
    "soreness",
    "fatigue",
    "stress",
    "mood",
    "motivation",
    "injury",
    "hydration",
    "steps",
)
MIN_RUNNING_THRESHOLD_PACE_SECONDS_PER_KM = 120.0
MAX_RUNNING_THRESHOLD_PACE_SECONDS_PER_KM = 900.0
MIN_SWIM_THRESHOLD_PACE_SECONDS_PER_100M = 50.0
MAX_SWIM_THRESHOLD_PACE_SECONDS_PER_100M = 300.0


class IntervalsICUError(RuntimeError):
    """Base Intervals.icu integration error.

    ``status_code`` carries the upstream HTTP status when the error originated
    from an HTTP response (e.g. 422 when a stream is not on an activity), so
    callers can distinguish a provider "no data" signal from a real failure.
    It is ``None`` for non-HTTP causes (network, JSON decode, configuration).
    """

    def __init__(self, message: str = "", status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class IntervalsICUConfigurationError(IntervalsICUError):
    """Raised when the integration is not configured."""


def _normalize_base_url(base_url: str) -> str:
    return (base_url or "https://intervals.icu").rstrip("/")


def _basic_auth_header(api_key: str) -> str:
    token = base64.b64encode(f"API_KEY:{api_key}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def dominant_sport(parts: Mapping[str, float]) -> str:
    """Return the dominant sport key for a planned day."""
    sport_priority = ("bike", "run", "swim")
    return max(sport_priority, key=lambda sport: float(parts.get(sport, 0.0) or 0.0))


def build_planned_workout_description(
    goal_type: str,
    distance: str,
    total_tss: float,
    parts: Mapping[str, float],
    session_template: Mapping[str, Any] | None = None,
) -> str:
    """Build a compact event description for planned Intervals.icu workouts."""
    if session_template and session_template.get("description"):
        return str(session_template["description"])
    return (
        "План из AI Trainer\n"
        f"Цель: {goal_type} / {distance}\n"
        f"Total TSS: {round(total_tss, 1)}\n"
        f"Run: {round(float(parts.get('run', 0.0) or 0.0), 1)}\n"
        f"Bike: {round(float(parts.get('bike', 0.0) or 0.0), 1)}\n"
        f"Swim: {round(float(parts.get('swim', 0.0) or 0.0), 1)}"
    )


def build_planned_event_payload(
    dt: datetime,
    total_tss: float,
    parts: Mapping[str, float],
    goal_type: str,
    distance: str,
    session_template: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """Convert one daily plan entry into an Intervals.icu event payload."""
    if float(total_tss or 0.0) <= 0:
        raise ValueError("Нельзя отправить в Intervals.icu день без тренировочной нагрузки.")

    sport = str(session_template.get("sport") or dominant_sport(parts)) if session_template else dominant_sport(parts)
    sport_type = {
        "bike": "Ride",
        "run": "Run",
        "swim": "Swim",
    }.get(sport, "Workout")
    start_dt = dt.replace(hour=7, minute=0, second=0, microsecond=0)
    return {
        "start_date_local": start_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "category": "WORKOUT",
        "name": str(session_template.get("export_name")) if session_template and session_template.get("export_name") else f"{goal_type} {distance} — {dt.strftime('%Y-%m-%d')}",
        "description": build_planned_workout_description(goal_type, distance, total_tss, parts, session_template=session_template),
        "type": sport_type,
        "icu_training_load": int(round(float(total_tss))),
    }


def build_planned_events(
    days: Sequence[tuple[datetime, float, Dict[str, float]]],
    goal_type: str,
    distance: str,
    minimum_tss: float = 1.0,
    session_templates: Sequence[Mapping[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Convert a slice of the daily plan into Intervals.icu event payloads."""
    events: List[Dict[str, Any]] = []
    for idx, (dt, total_tss, parts) in enumerate(days):
        if float(total_tss or 0.0) < minimum_tss:
            continue
        session_template = session_templates[idx] if session_templates and idx < len(session_templates) else None
        events.append(
            build_planned_event_payload(
                dt,
                total_tss,
                parts,
                goal_type,
                distance,
                session_template=session_template,
            )
        )
    return events


@dataclass(frozen=True)
class IntervalsICUClient:
    """Small personal-use Intervals.icu client based on API-key basic auth."""

    api_key: str
    athlete_id: str = "0"
    base_url: str = "https://intervals.icu"
    timeout_seconds: int = 15

    def is_configured(self) -> bool:
        return bool((self.api_key or "").strip())

    def connection_info(self) -> Dict[str, Any]:
        return {
            "configured": self.is_configured(),
            "athlete_id": str(self.athlete_id or "0"),
            "base_url": _normalize_base_url(self.base_url),
        }

    def list_calendars(self) -> Any:
        return self._request_json("GET", f"/api/v1/athlete/{self.athlete_id}/calendars")

    def get_athlete_profile(self) -> Any:
        return self._request_json("GET", f"/api/v1/athlete/{self.athlete_id}")

    def list_race_events(self, oldest: date, newest: date) -> List[Dict[str, Any]]:
        """Read and normalize A/B/C events inside a bounded date window."""
        if newest < oldest:
            raise ValueError("newest must not be before oldest")
        if (newest - oldest).days > 365:
            raise ValueError("Intervals.icu event discovery is limited to 365 days")
        payload = self._request_json(
            "GET",
            f"/api/v1/athlete/{self.athlete_id}/events",
            params={"oldest": oldest.isoformat(), "newest": newest.isoformat()},
        )
        rows = payload if isinstance(payload, list) else []
        return [event for row in rows if isinstance(row, Mapping) if (event := normalize_intervals_event(row))]

    @staticmethod
    def _validate_reconciliation_window(oldest: date, newest: date) -> None:
        if newest < oldest:
            raise ValueError("newest must not be before oldest")
        if (newest - oldest).days > MAX_RECONCILIATION_WINDOW_DAYS:
            raise ValueError(
                f"Intervals.icu reconciliation is limited to {MAX_RECONCILIATION_WINDOW_DAYS} days"
            )

    def list_activities(self, oldest: date, newest: date) -> List[Dict[str, Any]]:
        """Read provider fields required for identity and canonical summaries.

        Fail-closed (M1 §11 step 3 refinement 3 + review P1.2): a non-list payload,
        a non-mapping element, or an element with an INVALID ``id`` RAISES rather
        than being silently coerced to ``[]`` / dropped. Silently dropping would
        let a malformed response become a "clean empty" chunk that advances the
        cursor past the lost data. The windowed-sync adapter catches the resulting
        ``IntervalsICUError`` and marks the chunk dirty (no cursor advance).

        ``id`` must be a non-bool scalar (``str`` or ``int``) whose ``str().strip()``
        is non-empty (review P1.2): a complex id like ``[1]`` used to pass, normalize
        to ``intervals_[1]`` and persist, advancing the cursor. ``bool`` is excluded
        explicitly because it is an ``int`` subclass.
        """
        self._validate_reconciliation_window(oldest, newest)
        payload = self._request_json(
            "GET",
            f"/api/v1/athlete/{self.athlete_id}/activities",
            params={"oldest": oldest.isoformat(), "newest": newest.isoformat()},
        )
        if not isinstance(payload, list):
            raise IntervalsICUError(
                "Intervals.icu activities: expected a list response, got "
                f"{type(payload).__name__}"
            )
        fields = (
            "id",
            "external_id",
            # `source` attributes external_id to a provider namespace (GARMIN_CONNECT,
            # STRAVA, …). Without it, an external_id cannot be assumed to be a Garmin
            # id (ADR-0008 п.2 fail-closed matching).
            "source",
            "paired_event_id",
            # start_date is UTC; start_date_local is the athlete's local wall clock.
            # Keep them distinct so ingest never records local time as UTC.
            "start_date",
            "start_date_local",
            "type",
            "name",
            "icu_training_load",
            # Intervals distinguishes elapsed duration from moving duration.
            "elapsed_time",
            "moving_time",
            # #417: distance приходит в метрах — маппится в distance_km при ingest.
            "distance",
            "average_heartrate",
            "max_heartrate",
            "icu_average_watts",
            "total_elevation_gain",
            "calories",
            "description",
        )
        rows: List[Dict[str, Any]] = []
        for row in payload:
            if not isinstance(row, Mapping):
                raise IntervalsICUError(
                    "Intervals.icu activities: response contained a non-mapping entry "
                    "— refusing to advance past potentially lost data"
                )
            _validate_activity_id(row.get("id"))
            rows.append({field: row.get(field) for field in fields})
        return rows

    def get_activity_intervals(self, activity_id: str) -> Dict[str, Any]:
        """Fetch one activity with the intervals Intervals.icu already detected.

        ``GET /api/v1/activity/{id}?intervals=true`` returns the activity object
        with ``icu_intervals`` / ``icu_groups`` embedded (or the raw ``/intervals``
        DTO). We do NOT re-detect intervals locally (#390, #383) — we consume the
        provider result, the same pattern as ``icu_training_load``.

        Fail-closed: a non-mapping response RAISES ``IntervalsICUError`` instead of
        being coerced, so a malformed payload cannot masquerade as "no intervals".
        """
        _validate_activity_id(activity_id)
        payload = self._request_json(
            "GET",
            f"/api/v1/activity/{activity_id}",
            params={"intervals": "true"},
        )
        if not isinstance(payload, Mapping):
            raise IntervalsICUError(
                "Intervals.icu intervals: expected an object response, got "
                f"{type(payload).__name__}"
            )
        return dict(payload)

    def get_activity_streams(
        self, activity_id: str, types: str | None = None
    ) -> List[Mapping[str, Any]]:
        """Fetch time-series streams (e.g. watts) for one activity.

        ``GET /api/v1/activity/{id}/streams.json`` returns a LIST of stream
        objects, one per channel: ``[{"type": "watts", "data": [...],
        "valueType": ..., "allNull": false, ...}, ...]``. ``types`` is an
        optional comma-separated filter such as ``"watts"`` or
        ``"watts,heart_rate"``. Full streams are NOT persisted (#390 decision);
        this is the on-demand source for power curve (#382).

        Verified against the live API 2026-08-07 (spike for #382): the response
        is a list, NOT an object — earlier #390 contract (``Dict[str, list]``)
        was wrong and raised ``IntervalsICUError`` on a valid payload.

        Fail-closed like ``get_activity_intervals``.
        """
        _validate_activity_id(activity_id)
        params = {"types": types} if types else None
        payload = self._request_json(
            "GET",
            f"/api/v1/activity/{activity_id}/streams.json",
            params=params,
        )
        if not isinstance(payload, list):
            raise IntervalsICUError(
                "Intervals.icu streams: expected a list response, got "
                f"{type(payload).__name__}"
            )
        return [dict(stream) for stream in payload if isinstance(stream, Mapping)]

    def get_activity_best_efforts(
        self,
        activity_id: str,
        stream: str = "watts",
        duration: int = 60,
        count: int = 1,
    ) -> List[Mapping[str, Any]]:
        """Fetch the best (peak) efforts for one stream/duration (#382).

        ``GET /api/v1/activity/{id}/best-efforts?stream=watts&duration=60&count=N``
        returns ``{"efforts": [{start_index, end_index, average, duration,
        distance}, ...]}``. We consume the provider's result (same pattern as
        intervals in #390) — no local detector.

        A **422** ("Stream not on activity", e.g. a swim activity asked for
        watts) is a normal "no data" signal, NOT a failure: it returns an empty
        list. Verified against the live API 2026-08-07 (spike for #382). Other
        HTTP errors (5xx, network) still raise ``IntervalsICUError``.

        Fail-closed: a 200 whose body is not a mapping (or whose ``efforts`` is
        not a list) raises instead of being coerced.
        """
        _validate_activity_id(activity_id)
        params = {"stream": stream, "duration": str(int(duration)), "count": str(int(count))}
        try:
            payload = self._request_json(
                "GET",
                f"/api/v1/activity/{activity_id}/best-efforts",
                params=params,
            )
        except IntervalsICUError as exc:
            if exc.status_code == 422:
                return []
            raise
        if not isinstance(payload, Mapping):
            raise IntervalsICUError(
                "Intervals.icu best-efforts: expected an object response, got "
                f"{type(payload).__name__}"
            )
        efforts = payload.get("efforts")
        if efforts is None:
            return []
        if not isinstance(efforts, list):
            raise IntervalsICUError("Intervals.icu best-efforts: `efforts` must be a list")
        return [dict(effort) for effort in efforts if isinstance(effort, Mapping)]

    def get_activity_power_curve(self, activity_id: str) -> List[Mapping[str, Any]]:
        """Fetch the activity's power curve (peak power per duration, #382).

        ``GET /api/v1/activity/{id}/power-curves`` returns a list of one
        PowerCurve object: ``[{id, stream_type, weight, secs: [...],
        values: [...], watts_per_kg: [...], start_index, end_index,
        vo2max_5m, compound_score_5m, ...}]`` (135 standard durations 1s…2700s).
        Verified against the live API 2026-08-07 (spike for #382).

        Activities without power (swim/run without a power meter) return an
        empty list (200) — fail-open "no curve", not an error. Fail-closed: a
        200 that is not a list raises.
        """
        _validate_activity_id(activity_id)
        payload = self._request_json(
            "GET",
            f"/api/v1/activity/{activity_id}/power-curves",
        )
        if not isinstance(payload, list):
            raise IntervalsICUError(
                "Intervals.icu power-curves: expected a list response, got "
                f"{type(payload).__name__}"
            )
        return [dict(curve) for curve in payload if isinstance(curve, Mapping)]

    def list_wellness(self, oldest: date, newest: date) -> List[Dict[str, Any]]:
        """Read only recovery inputs used by the canonical M4 mapping.

        The provider's readiness and CTL/ATL fields are deliberately not
        requested.  Malformed rows fail closed so the wellness cursor cannot
        advance past data that was silently dropped.
        """
        self._validate_reconciliation_window(oldest, newest)
        payload = self._request_json(
            "GET",
            f"/api/v1/athlete/{self.athlete_id}/wellness",
            params={
                "oldest": oldest.isoformat(),
                "newest": newest.isoformat(),
                "fields": ",".join(WELLNESS_FIELDS),
            },
        )
        if not isinstance(payload, list):
            raise IntervalsICUError(
                "Intervals.icu wellness: expected a list response, got "
                f"{type(payload).__name__}"
            )
        rows: List[Dict[str, Any]] = []
        for row in payload:
            if not isinstance(row, Mapping):
                raise IntervalsICUError(
                    "Intervals.icu wellness: response contained a non-mapping entry"
                )
            raw_day = row.get("id")
            if (
                not isinstance(raw_day, str)
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_day)
            ):
                raise IntervalsICUError(
                    f"Intervals.icu wellness: invalid local date id {raw_day!r}"
                )
            try:
                date.fromisoformat(raw_day)
            except ValueError as exc:
                raise IntervalsICUError(
                    f"Intervals.icu wellness: invalid local date id {raw_day!r}"
                ) from exc
            # Preserve the provider row for observability/forward compatibility;
            # the pure normalizer below is the bounded canonical projection and
            # deliberately ignores provider readiness/CTL/ATL.
            rows.append(dict(row))
        return rows

    def list_workout_events(
        self, oldest: date, newest: date, *, strict: bool = False,
    ) -> List[Dict[str, Any]]:
        """Read bounded WORKOUT identity evidence, with fail-closed preflight when requested."""
        self._validate_reconciliation_window(oldest, newest)
        payload = self._request_json(
            "GET",
            f"/api/v1/athlete/{self.athlete_id}/events",
            params={"oldest": oldest.isoformat(), "newest": newest.isoformat()},
        )
        if strict and (
            not isinstance(payload, list)
            or any(
                not isinstance(row, Mapping)
                or not isinstance(row.get("category"), str)
                or not row["category"].strip()
                for row in payload
            )
        ):
            raise IntervalsICUError("Не удалось подтвердить состояние календаря Intervals.icu.")
        fields = (
            "id",
            "external_id",
            "uid",
            "category",
            "start_date_local",
            "type",
            "name",
            "workout_doc",
            "moving_time",
        )
        return [
            {field: row.get(field) for field in fields}
            for row in (payload if isinstance(payload, list) else [])
            if isinstance(row, Mapping) and str(row.get("category") or "").upper() == "WORKOUT"
        ]

    def get_workout_event(self, event_id: int) -> Dict[str, Any]:
        """Read one exact WORKOUT event independently of the current calendar window."""
        if type(event_id) is not int or event_id <= 0:
            raise IntervalsICUError("Некорректный идентификатор тренировки Intervals.icu.")
        row = self._request_json(
            "GET", f"/api/v1/athlete/{self.athlete_id}/events/{event_id}",
        )
        if (
            not isinstance(row, Mapping)
            or type(row.get("id")) is not int
            or row["id"] != event_id
            or row.get("category") != "WORKOUT"
        ):
            raise IntervalsICUError("Intervals.icu не вернул запрошенную тренировку.")
        return dict(row)

    def test_connection(self) -> Dict[str, Any]:
        calendars = self.list_calendars()
        return {
            "ok": True,
            "calendar_count": len(calendars) if isinstance(calendars, list) else None,
            "calendars": calendars,
        }

    def create_event(self, event_payload: Mapping[str, Any]) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/api/v1/athlete/{self.athlete_id}/events",
            payload=dict(event_payload),
        )

    def create_events(self, event_payloads: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        created: List[Dict[str, Any]] = []
        for payload in event_payloads:
            created.append(self.create_event(payload))
        return created

    def upsert_events_by_external_id(
        self,
        event_payloads: Iterable[Mapping[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Upsert events using the caller-owned Intervals.icu external_id."""
        payload = [dict(item) for item in event_payloads]
        if not payload:
            return []
        response = self._request_json(
            "POST",
            f"/api/v1/athlete/{self.athlete_id}/events/bulk",
            payload=payload,
            params={
                "upsert": "true",
                "upsertOnUid": "false",
                "updatePlanApplied": "true",
            },
        )
        return [dict(item) for item in response if isinstance(item, Mapping)] if isinstance(response, list) else []

    def delete_events(self, event_payloads: Iterable[Mapping[str, Any]]) -> int:
        payload = [
            {
                "id": item.get("id"),
                "external_id": item.get("external_id"),
            }
            for item in event_payloads
            if item.get("id") is not None
        ]
        if not payload:
            return 0
        response = self._request_json(
            "PUT",
            f"/api/v1/athlete/{self.athlete_id}/events/bulk-delete",
            payload=payload,
        )
        return int(response.get("eventsDeleted") or 0) if isinstance(response, Mapping) else 0

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Any | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        if not self.is_configured():
            raise IntervalsICUConfigurationError(
                "Intervals.icu не настроен. Укажите INTERVALS_ICU_API_KEY в .env."
            )

        headers = {
            "Accept": "application/json",
            "Authorization": _basic_auth_header(self.api_key),
            "User-Agent": DEFAULT_USER_AGENT,
        }
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")

        query_string = ""
        if params:
            query_string = f"?{urlparse.urlencode(params)}"

        request = urlrequest.Request(
            f"{_normalize_base_url(self.base_url)}{path}{query_string}",
            data=body,
            headers=headers,
            method=method,
        )

        try:
            with urlrequest.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8").strip()
        except urlerror.HTTPError as exc:
            message = _decode_http_error(exc)
            raise IntervalsICUError(message, status_code=exc.code) from exc
        except urlerror.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise IntervalsICUError(f"Не удалось подключиться к Intervals.icu: {reason}") from exc
        except TimeoutError as exc:
            raise IntervalsICUError(
                f"Не удалось подключиться к Intervals.icu: {exc}"
            ) from exc

        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise IntervalsICUError("Intervals.icu вернул ответ, который не удалось разобрать как JSON.") from exc


def _validate_activity_id(raw_id: Any) -> None:
    """Strict provider-activity id gate (review P1.2).

    ``id`` must be a NON-bool scalar (``str`` or ``int``) whose ``str().strip()``
    is non-empty. ``bool`` is rejected explicitly (it is an ``int`` subclass); a
    complex type (list/dict) or a None/empty/whitespace value is rejected too.
    Without this a payload like ``{"id": [1]}`` passed ``is not None``, normalized
    to ``intervals_[1]`` and persisted, advancing the cursor past garbage data.
    """
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
        raise IntervalsICUError(
            f"Intervals.icu activities: id must be a scalar str/int, got {raw_id!r}"
        )
    if not str(raw_id).strip():
        raise IntervalsICUError("Intervals.icu activities: id must be non-empty")


def _decode_http_error(exc: urlerror.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8").strip()
    except Exception:
        raw = ""
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            message = payload.get("message") or payload.get("error") or payload.get("detail")
            if message:
                return f"Intervals.icu вернул HTTP {exc.code}: {message}"
        return f"Intervals.icu вернул HTTP {exc.code}: {raw}"
    return f"Intervals.icu вернул HTTP {exc.code}."


def get_client() -> IntervalsICUClient:
    """Return a client configured from application settings."""
    return IntervalsICUClient(
        api_key=Settings.INTERVALS_ICU_API_KEY or "",
        athlete_id=str(Settings.INTERVALS_ICU_ATHLETE_ID or "0"),
        base_url=Settings.INTERVALS_ICU_BASE_URL or "https://intervals.icu",
    )


def is_configured() -> bool:
    return get_client().is_configured()


def connection_info() -> Dict[str, Any]:
    return get_client().connection_info()


def test_connection() -> Dict[str, Any]:
    return get_client().test_connection()


def push_planned_events(event_payloads: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return get_client().create_events(event_payloads)


def list_race_events(oldest: date, newest: date) -> List[Dict[str, Any]]:
    """Return read-only normalized race events from the configured account."""
    return get_client().list_race_events(oldest, newest)


def get_activity_intervals(activity_id: str) -> Dict[str, Any]:
    """Return one activity with detected intervals (read-only, #390)."""
    return get_client().get_activity_intervals(activity_id)


def get_activity_streams(
    activity_id: str, types: str | None = None
) -> List[Mapping[str, Any]]:
    """Return time-series streams for one activity (read-only, #390)."""
    return get_client().get_activity_streams(activity_id, types=types)


def get_activity_best_efforts(
    activity_id: str,
    stream: str = "watts",
    duration: int = 60,
    count: int = 1,
) -> List[Mapping[str, Any]]:
    """Return the best efforts for one stream/duration (read-only, #382).

    Returns an empty list when the stream is not on the activity (HTTP 422),
    e.g. watts on a swim — not an error.
    """
    return get_client().get_activity_best_efforts(
        activity_id, stream=stream, duration=duration, count=count
    )


def get_activity_power_curve(activity_id: str) -> List[Mapping[str, Any]]:
    """Return the activity's power curve (read-only, #382).

    Returns an empty list for activities without power (swim/run).
    """
    return get_client().get_activity_power_curve(activity_id)


_CYCLING_SETTING_TYPES = frozenset({
    "Ride", "VirtualRide", "MountainBike", "MountainBikeRide", "Gravel",
    "GravelRide", "Track", "Cyclocross", "EBikeRide", "EMountainBikeRide",
})


def _cycling_sport_settings(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """Select general cycling FTP by exact Ride identity (#951).

    Shared cycling aliases are one group, not separate settings. The
    eFTPSupported flag is a capability, not proof of sport identity;
    it is only a compatibility hint for an exclusively untyped profile.
    """
    entries = [
        entry for entry in raw.get("sportSettings") or []
        if isinstance(entry, Mapping)
    ]
    rides = [
        entry for entry in entries
        if isinstance(entry.get("types"), list) and "Ride" in entry["types"]
    ]
    if rides:
        if len(rides) != 1:
            return {}
        ride = rides[0]
        if all(
            isinstance(kind, str) and kind in _CYCLING_SETTING_TYPES
            for kind in ride["types"]
        ):
            return ride
        return {}

    # Explicit non-Ride or malformed identity blocks legacy guessing.
    for entry in entries:
        types = entry.get("types")
        if types is not None and not (isinstance(types, list) and not types):
            return {}
    legacy = [entry for entry in entries if entry.get("eFTPSupported") is True]
    return legacy[0] if len(legacy) == 1 else {}


def _cycling_ftp_watts(value: Any) -> float | None:
    """Bound imported JSON numbers without coercing strings or bools.

    Range-check before float conversion to reject huge integers safely.
    Fractional watts are kept; the manual journal has its own integer rule.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 1 <= value <= 1000:
        return None
    return float(value)


def _running_sport_settings(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the one exact Run settings entry, or fail closed on ambiguity."""
    matches: list[Mapping[str, Any]] = []
    for entry in raw.get("sportSettings") or []:
        if not isinstance(entry, Mapping):
            continue
        types = entry.get("types")
        if isinstance(types, list) and "Run" in types:
            matches.append(entry)
    return matches[0] if len(matches) == 1 else {}


def _running_threshold_pace_seconds_per_km(value: Any) -> float | None:
    """Convert Intervals.icu metres/second to bounded seconds/kilometre."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    speed_metres_per_second = float(value)
    if not math.isfinite(speed_metres_per_second) or speed_metres_per_second <= 0:
        return None
    # Bound reciprocal floating-point noise before applying the inclusive
    # validation interval (e.g. 1000 / (1000 / 120) can be 119.9999999999).
    seconds_per_km = round(1000.0 / speed_metres_per_second, 6)
    if not (
        MIN_RUNNING_THRESHOLD_PACE_SECONDS_PER_KM
        <= seconds_per_km
        <= MAX_RUNNING_THRESHOLD_PACE_SECONDS_PER_KM
    ):
        return None
    return seconds_per_km


def _swimming_sport_settings(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the one exact Swim settings entry, or fail closed on ambiguity."""
    matches: list[Mapping[str, Any]] = []
    for entry in raw.get("sportSettings") or []:
        if not isinstance(entry, Mapping):
            continue
        types = entry.get("types")
        if isinstance(types, list) and "Swim" in types:
            matches.append(entry)
    return matches[0] if len(matches) == 1 else {}


def _lthr_by_sport(settings: list[Any]) -> dict[str, dict[str, Any]]:
    """Only exact labels can prove identity. Aliases can expose a conflict."""
    labels = {"Ride": "bike", "Run": "run", "Swim": "swim"}
    known = {
        **labels, "VirtualRide": "bike", "MountainBikeRide": "bike",
        "GravelRide": "bike", "VirtualRun": "run", "TrailRun": "run",
    }
    slots = {sport: {"status": "missing", "bpm": None} for sport in labels.values()}
    seen: set[str] = set()
    for entry in settings:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("types"), list):
            continue
        kinds = {kind for kind in entry["types"] if isinstance(kind, str)}
        sports = {known[kind] for kind in kinds if kind in known}
        if len(sports) > 1:
            for sport in sports:
                slots[sport] = {"status": "ambiguous", "bpm": None}
            seen.update(sports)
            continue
        for kind in labels.keys() & kinds:
            sport = labels[kind]
            value = entry.get("lthr")
            if sport in seen:
                slots[sport] = {"status": "ambiguous", "bpm": None}
            elif valid_lthr_bpm(value):
                slots[sport] = {"status": "valid", "bpm": value}
            elif value is not None:
                slots[sport] = {"status": "invalid", "bpm": None}
            seen.add(sport)
    return slots


def _legacy_lthr(settings: list[Any], bike: Mapping[str, Any]) -> float | None:
    """Retain the original FTP-capable scalar, including old untyped profiles."""
    candidates = [s for s in settings if isinstance(s, Mapping) and s.get("eFTPSupported")]
    if len(candidates) != 1 or bike["status"] == "ambiguous":
        return None
    candidate = candidates[0]
    types = candidate.get("types")
    if types and (not isinstance(types, list) or "Ride" not in types):
        return None
    value = candidate.get("lthr")
    return float(value) if valid_lthr_bpm(value) else None


def _swim_threshold_pace_seconds_per_100m(value: Any) -> float | None:
    """Convert Intervals.icu metres/second speed to bounded seconds/100 metres.

    Intervals.icu stores the swim threshold pace (CSS) as SPEED in m/s, exactly
    like the run entry (the back-end/API always uses m/s for speed; the display
    units like SECS_100M are a UI hint only). The canonical local unit mirrors
    the run precedent: explicit seconds per fixed distance, here 100 metres.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    speed_metres_per_second = float(value)
    if not math.isfinite(speed_metres_per_second) or speed_metres_per_second <= 0:
        return None
    seconds_per_100m = round(100.0 / speed_metres_per_second, 6)
    if not (
        MIN_SWIM_THRESHOLD_PACE_SECONDS_PER_100M
        <= seconds_per_100m
        <= MAX_SWIM_THRESHOLD_PACE_SECONDS_PER_100M
    ):
        return None
    return seconds_per_100m


def normalize_athlete_profile(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Flatten Intervals profile signals into explicit local canonical units.

    Missing or unusable scalar fields return None. Each sport-specific
    LTHR also carries its own reason when no threshold can be used.
    """
    if not isinstance(raw, dict):
        return {
            "ftp": None,
            "weight_kg": None,
            "lthr": None,
            "lthr_by_sport": None,
            "threshold_pace_seconds_per_km": None,
            "swim_threshold_pace_seconds_per_100m": None,
        }

    if not isinstance(raw.get("sportSettings"), list):
        raw = {**raw, "sportSettings": []}
    slots = _lthr_by_sport(raw["sportSettings"])
    cycling = _cycling_sport_settings(raw)
    running = _running_sport_settings(raw)
    swimming = _swimming_sport_settings(raw)

    def _positive_number(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    return {
        "ftp": _cycling_ftp_watts(cycling.get("ftp")),
        "weight_kg": _positive_number(raw.get("icu_weight")),
        # Preserve the bike-associated legacy scalar for existing TSS
        # consumers. Sport-scoped prescription input lives in lthr_by_sport.
        "lthr": _legacy_lthr(raw["sportSettings"], slots["bike"]),
        "lthr_by_sport": slots,
        "threshold_pace_seconds_per_km": (
            _running_threshold_pace_seconds_per_km(
                running.get("threshold_pace")
            )
        ),
        "swim_threshold_pace_seconds_per_100m": (
            _swim_threshold_pace_seconds_per_100m(
                swimming.get("threshold_pace")
            )
        ),
    }


def sync_athlete_profile(database: Any) -> Dict[str, Any]:
    """Fetch and persist Intervals FTP/weight/LTHR/running threshold pace.

    A missing configuration or a failed request is reported back
    as ``{"synced": False, "reason": ...}`` so a caller can fold it into its
    warnings. Database errors propagate to the transaction owner.
    """
    client = get_client()
    if not client.is_configured():
        return {"synced": False, "reason": "not_configured", "profile": None}

    try:
        raw_profile = client.get_athlete_profile()
    except IntervalsICUError as exc:
        return {"synced": False, "reason": str(exc), "profile": None}

    profile = normalize_athlete_profile(raw_profile)
    previous = database.get_athlete_profile()
    threshold_pace = profile.get("threshold_pace_seconds_per_km")
    if threshold_pace is not None:
        threshold_provenance = {
            "threshold_pace_source": "intervals_icu",
            # Database.save_athlete_profile stamps CURRENT_TIMESTAMP for a
            # newly observed pace when this is omitted.
            "threshold_pace_synced_at": None,
        }
    elif previous and previous.get("threshold_pace_seconds_per_km") is not None:
        profile["threshold_pace_seconds_per_km"] = previous.get(
            "threshold_pace_seconds_per_km"
        )
        threshold_provenance = {
            "threshold_pace_source": previous.get("threshold_pace_source"),
            "threshold_pace_synced_at": previous.get("threshold_pace_synced_at"),
        }
    else:
        threshold_provenance = {
            "threshold_pace_source": None,
            "threshold_pace_synced_at": None,
        }

    swim_threshold_pace = profile.get("swim_threshold_pace_seconds_per_100m")
    if swim_threshold_pace is not None:
        swim_provenance = {
            "swim_threshold_pace_source": "intervals_icu",
            "swim_threshold_pace_synced_at": None,
        }
    elif previous and previous.get("swim_threshold_pace_seconds_per_100m") is not None:
        profile["swim_threshold_pace_seconds_per_100m"] = previous.get(
            "swim_threshold_pace_seconds_per_100m"
        )
        swim_provenance = {
            "swim_threshold_pace_source": previous.get("swim_threshold_pace_source"),
            "swim_threshold_pace_synced_at": previous.get(
                "swim_threshold_pace_synced_at"
            ),
        }
    else:
        swim_provenance = {
            "swim_threshold_pace_source": None,
            "swim_threshold_pace_synced_at": None,
        }

    database.save_athlete_profile(
        {
            **profile,
            **threshold_provenance,
            **swim_provenance,
            "source": "intervals_icu",
        }
    )
    stored = database.get_athlete_profile()
    return {"synced": True, "reason": None, "profile": stored or profile}
