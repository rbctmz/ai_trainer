"""Headless, historically bounded readiness snapshot builder.

All product surfaces use this module.  ``api.readiness_snapshot`` remains a
compatibility import only, so API code contains no private business rules.
"""
from __future__ import annotations

from copy import deepcopy

from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from data.database import Database
from models.load_metrics import canonical_activities_frame, saved_load_for_display
from models.readiness import (
    FACTOR_WEIGHTS,
    INTERVENTION_BLOCKED_NO_ELIGIBLE,
    LOAD_METRICS_WINDOW_DAYS,
    OBSERVATION_CONFIRMED_TODAY,
    OBSERVATION_INVALID,
    OBSERVATION_MISSING,
    OBSERVATION_OUTDATED,
    OBSERVATION_UNVERIFIED,
    PRIMARY_RECOVERY_KEYS,
    compute_readiness_today,
)
from models.recovery_response import READINESS_SNAPSHOT_RULE_VERSION
from utils.athlete_time import athlete_local_date


PRIMARY_INPUTS = ("sleep", "hrv", "resting_hr")
FACTOR_LABELS = {
    "sleep": "Сон",
    "hrv": "HRV",
    "resting_hr": "Пульс покоя",
    "training_readiness": "Готовность устройства",
    "stress": "Стресс",
    "tsb": "Баланс нагрузки (TSB)",
}


def _bounded(frame: pd.DataFrame | None, as_of: date) -> pd.DataFrame | None:
    """Return only rows observable on or before ``as_of``."""
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return frame
    if "date" not in frame.columns:
        return frame.iloc[0:0].copy()
    result = frame.copy()
    parsed = pd.to_datetime(result["date"], errors="coerce")
    return result.loc[parsed.notna() & (parsed.dt.date <= as_of)].copy()


def _build_measured_readiness_snapshot(
    db: Database,
    *,
    stale_after_days: int = 2,
    as_of: date | None = None,
    observed_at_utc: datetime | None = None,
    load_revision: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the canonical JSON-safe readiness fact without look-ahead."""
    anchor = as_of or athlete_local_date()
    observed = observed_at_utc or datetime.now(timezone.utc)
    if observed.tzinfo is None:
        raise ValueError("observed_at_utc must be timezone-aware")
    observed_text = observed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )
    try:
        sleep_df = _bounded(db.get_sleep_data(36500), anchor)
        hrv_df = _bounded(db.get_hrv_data(36500), anchor)
        health_df = _bounded(db.get_daily_health(36500), anchor)
        training_df = _bounded(db.get_training_status_history(36500), anchor)
        activity_rows = canonical_activities_frame(db, anchor) if load_revision is None else None
        activities_df = _bounded(activity_rows, anchor)
    except Exception:
        return _unknown_snapshot(
            reason="Недостаточно данных readiness: не удалось прочитать локальную базу.",
            anchor=anchor,
            observed_at_utc=observed_text,
        )

    result = compute_readiness_today(
        sleep_df,
        hrv_df,
        health_df,
        training_df,
        activities_df,
        today=anchor,
        max_value_age_days=None,
        load_revision=load_revision,
    )
    score = result["score"]
    if score is None:
        return _unknown_snapshot(
            reason="Недостаточно данных для расчёта readiness snapshot.",
            anchor=anchor,
            observed_at_utc=observed_text,
        )

    computed_at = result["as_of_date"]
    stale = bool(computed_at and _is_stale(computed_at, stale_after_days, anchor=anchor))
    factor_keys = {factor["key"] for factor in result["factors"]}
    missing_inputs = [key for key in PRIMARY_INPUTS if key not in factor_keys]
    completeness = round(
        len([key for key in PRIMARY_INPUTS if key in factor_keys]) / len(PRIMARY_INPUTS), 2
    )
    status = "stale" if stale else result["status"]
    is_provisional = bool(stale or missing_inputs)
    factors = [dict(factor) for factor in result["factors"]]
    stress_factor = _stress_reference_factor(hrv_df)
    if stress_factor is not None:
        factors.append(stress_factor)
    tsb = dict(result["tsb"])
    tsb.setdefault("as_of", anchor.isoformat())

    provenance = {
        "as_of_date": anchor.isoformat(),
        "observed_at_utc": observed_text,
        "sources": {
            "sleep": _latest_date(sleep_df),
            "hrv": _latest_date(hrv_df),
            "daily_health": _latest_date(health_df),
            "training_status": _latest_date(training_df),
            "activities": load_revision["data_through"] if load_revision else _latest_date(activities_df),
        },
        "metric_sources": {
            "sleep": _latest_metric_source(
                sleep_df,
                _sleep_source_column(result["factors"]),
            ),
            "hrv": _latest_metric_source(hrv_df, "rmssd_source"),
            "resting_hr": _latest_metric_source(health_df, "resting_hr_source"),
        },
    }
    return {
        "score": score,
        "status": status,
        "computed_at": computed_at,
        "as_of_date": anchor.isoformat(),
        "observed_at_utc": observed_text,
        "rule_version": READINESS_SNAPSHOT_RULE_VERSION,
        "is_provisional": is_provisional,
        "source_completeness": completeness,
        "factors": factors,
        "missing_inputs": missing_inputs,
        "stale": stale,
        "reason": _reason(
            score=score,
            stale=stale,
            missing_inputs=missing_inputs,
            computed_at=computed_at,
        ),
        "drivers": result["drivers"],
        "tsb": tsb,
        "confidence": result["confidence"],
        "input_provenance": provenance,
        # Issue #557 M2: additive freshness/intervention channel. Legacy keys
        # above (score, confidence, stale, source_completeness, is_provisional)
        # keep their exact previous semantics.
        "freshness": build_readiness_freshness(result, anchor=anchor),
        "intervention_score": result.get("intervention_score"),
        "intervention_confidence": float(result.get("intervention_confidence") or 0.0),
        "eligible_inputs": list(result.get("eligible_inputs") or []),
        "ineligible_inputs": list(result.get("ineligible_inputs") or []),
        "intervention_blocked_reason": result.get("intervention_blocked_reason"),
    }


def build_readiness_freshness(result: dict[str, Any], *, anchor: date) -> dict[str, Any]:
    """Per-factor freshness verdict plus the aggregate intervention state.

    Пять корзин повторяют статусы модели; `invalid` (дата измерения позже
    anchor) не сливается с `unverified`, чтобы поверхность могла честно показать
    некорректную будущую дату. Reference-факторы вне ``FACTOR_WEIGHTS``
    (например ``stress``) в корзины не попадают: они не влияют на вмешательство.

    ``state``: ``data_gap``, когда интервенционный score не посчитан;
    ``provisional``, когда хотя бы одно primary-измерение не подтверждено
    сегодня; ``fresh`` только когда все primary-измерения подтверждены.
    """
    buckets: dict[str, list[str]] = {
        OBSERVATION_CONFIRMED_TODAY: [],
        OBSERVATION_OUTDATED: [],
        OBSERVATION_UNVERIFIED: [],
        OBSERVATION_INVALID: [],
        OBSERVATION_MISSING: [],
    }
    seen: set[str] = set()
    for factor in result.get("factors") or []:
        key = str(factor.get("key") or "")
        status = factor.get("observation_status")
        if key not in FACTOR_WEIGHTS or status not in buckets:
            continue
        buckets[status].append(key)
        seen.add(key)
    for key in FACTOR_WEIGHTS:
        if key not in seen:
            buckets[OBSERVATION_MISSING].append(key)

    intervention_score = result.get("intervention_score")
    primary_confirmed = all(
        key in buckets[OBSERVATION_CONFIRMED_TODAY] for key in PRIMARY_RECOVERY_KEYS
    )
    if intervention_score is None:
        state = "data_gap"
    elif not primary_confirmed:
        state = "provisional"
    else:
        state = "fresh"

    return {
        "state": state,
        "anchor": anchor.isoformat(),
        "confirmed_today": buckets[OBSERVATION_CONFIRMED_TODAY],
        "outdated": buckets[OBSERVATION_OUTDATED],
        "unverified": buckets[OBSERVATION_UNVERIFIED],
        "invalid": buckets[OBSERVATION_INVALID],
        "missing": buckets[OBSERVATION_MISSING],
        "intervention_eligible": list(result.get("eligible_inputs") or []),
        "blocked_reason": result.get("intervention_blocked_reason"),
    }


def _unknown_snapshot(*, reason: str, anchor: date, observed_at_utc: str) -> dict[str, Any]:
    return {
        "score": None,
        "status": "unknown",
        "computed_at": None,
        "as_of_date": anchor.isoformat(),
        "observed_at_utc": observed_at_utc,
        "rule_version": READINESS_SNAPSHOT_RULE_VERSION,
        "is_provisional": True,
        "source_completeness": 0.0,
        "factors": [],
        "missing_inputs": list(PRIMARY_INPUTS),
        "stale": False,
        "reason": reason,
        "drivers": [],
        "tsb": {
            "ctl": None,
            "atl": None,
            "tsb": None,
            "window_days": LOAD_METRICS_WINDOW_DAYS,
            "as_of": anchor.isoformat(),
        },
        "confidence": 0.0,
        # Issue #557 M2: same additive shape as a measured snapshot, so consumers
        # never branch on key presence.
        "freshness": {
            "state": "data_gap",
            "anchor": anchor.isoformat(),
            "confirmed_today": [],
            "outdated": [],
            "unverified": [],
            "invalid": [],
            "missing": list(FACTOR_WEIGHTS),
            "intervention_eligible": [],
            "blocked_reason": INTERVENTION_BLOCKED_NO_ELIGIBLE,
        },
        "intervention_score": None,
        "intervention_confidence": 0.0,
        "eligible_inputs": [],
        "ineligible_inputs": [],
        "intervention_blocked_reason": INTERVENTION_BLOCKED_NO_ELIGIBLE,
        "input_provenance": {
            "as_of_date": anchor.isoformat(),
            "observed_at_utc": observed_at_utc,
            "sources": {},
            "metric_sources": {},
        },
    }


def _latest_date(frame: pd.DataFrame | None) -> str | None:
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty or "date" not in frame:
        return None
    parsed = pd.to_datetime(frame["date"], errors="coerce").dropna()
    return parsed.max().date().isoformat() if not parsed.empty else None


def _latest_metric_source(
    frame: pd.DataFrame | None,
    column: str,
) -> str | None:
    if (
        frame is None
        or not isinstance(frame, pd.DataFrame)
        or frame.empty
        or "date" not in frame
        or column not in frame
    ):
        return None
    ordered = frame.assign(
        _source_date=pd.to_datetime(frame["date"], errors="coerce")
    ).sort_values("_source_date", ascending=False)
    for value in ordered[column].tolist():
        if value is not None and not pd.isna(value) and str(value).strip():
            return str(value).strip()
    return None


def _sleep_source_column(factors: list[dict[str, Any]]) -> str:
    """Select provenance for the sleep metric the readiness model actually used."""
    factor = next((item for item in factors if item.get("key") == "sleep"), None)
    if factor and factor.get("source") == "total_sleep_minutes":
        return "total_sleep_source"
    return "sleep_score_source"


def _stress_reference_factor(hrv_df: pd.DataFrame | None) -> dict[str, Any] | None:
    if hrv_df is None or not isinstance(hrv_df, pd.DataFrame) or hrv_df.empty:
        return None
    if "stress_score" not in hrv_df.columns or "date" not in hrv_df.columns:
        return None
    try:
        latest = hrv_df.assign(_date=pd.to_datetime(hrv_df["date"], errors="coerce")).sort_values(
            "_date", ascending=False
        ).iloc[0]
        raw = latest.get("stress_score")
        if raw is None or pd.isna(raw) or pd.isna(latest.get("_date")):
            return None
        source_date = latest["_date"].date().isoformat()
        return {
            "key": "stress",
            "label": FACTOR_LABELS["stress"],
            "score": None,
            "weight": None,
            "raw_value": round(float(raw), 1),
            "baseline": None,
            "deviation": None,
            "evidence": f"Стресс {float(raw):.0f}/100 (справочно, в fusion не входит)",
            "source": "hrv_data.stress_score",
            "stale_input": False,
            "as_of": source_date,
        }
    except Exception:
        return None


def _is_stale(value: str, stale_after_days: int, *, anchor: date) -> bool:
    try:
        parsed = datetime.fromisoformat(str(value)[:10]).date()
    except ValueError:
        return False
    return (anchor - parsed).days > stale_after_days


def _reason(
    *, score: float | None, stale: bool, missing_inputs: list[str], computed_at: str | None
) -> str:
    if score is None:
        return "Недостаточно данных для расчёта readiness snapshot."
    if stale:
        return f"Readiness рассчитан по устаревшим данным от {computed_at}."
    if missing_inputs:
        labels = ", ".join(FACTOR_LABELS.get(key, key) for key in missing_inputs)
        return f"Readiness рассчитан по частичным данным; отсутствуют: {labels}."
    return "Readiness рассчитан по полному набору основных recovery-сигналов."


def project_persisted_readiness_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    """Restore the public snapshot shape from one immutable capture row.

    Preserve captured freshness/intervention evidence instead of recomputing
    it against newer inputs. Older rows without snapshot_json use their stored
    columns; no current measurements are read to fill a historical capture.
    """
    captured = deepcopy(row.get("snapshot") or {})
    for key in (
        "score", "status", "confidence", "is_provisional", "source_completeness",
        "factors", "drivers", "missing_inputs", "stale", "tsb",
    ):
        if key in row:
            captured[key] = deepcopy(row[key])
    captured.setdefault("computed_at", row.get("as_of_date"))
    captured.setdefault("reason", "Сохранённый снимок готовности.")
    for key in ("id", "revision", "capture_mode", "local_date", "observed_at_utc"):
        captured[key] = row.get(key)
    captured["as_of_date"] = row.get("as_of_date") or row.get("local_date")
    return captured


def build_readiness_snapshot(
    db: Database, *, stale_after_days: int = 2, as_of: date | None = None,
    observed_at_utc: datetime | None = None,
    prefer_persisted_load: bool = False,
) -> dict[str, Any]:
    """Read current measurements. Only product readers opt into saved load.

    A new post-sync capture and historical analytics must always measure
    the underlying activities, never recursively copy a previous capture.
    """
    from services.subjective_wellness import build_subjective_wellness

    anchor = as_of or athlete_local_date()
    result = _build_measured_readiness_snapshot(
        db, stale_after_days=stale_after_days, as_of=anchor,
        observed_at_utc=observed_at_utc,
        load_revision=saved_load_for_display(db, anchor) if prefer_persisted_load else None,
    )
    result["subjective_wellness"] = build_subjective_wellness(db, as_of=anchor)
    return result
