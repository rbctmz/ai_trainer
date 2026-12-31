"""Оценка LTHR history_v1 по завершённым дням одной дисциплины (#953)."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from math import floor, isclose, isfinite
from statistics import median

from utils.product_semantics import normalize_sport_key


HISTORY_DAYS = 90


def _number(value: object) -> float | None:
    if type(value) not in (float, int):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if isfinite(number) else None


@dataclass(frozen=True)
class _Part:
    avg_hr: float | None
    max_hr: float | None
    moving_s: float | None
    elapsed_s: float | None
    measure: float | None  # Ватты велосипеда или метры бега / плавания.
    start: float | None = None
    rpe: int | None = None

    def valid_hr(self) -> bool:
        return (
            self.avg_hr is not None and 80 <= self.avg_hr <= 220
            and self.max_hr is not None and self.avg_hr < self.max_hr <= 240
            and round(self.max_hr - self.avg_hr, 10) <= 25
        )

    def continuous(self, duration_s: float) -> bool:
        return (
            self.moving_s is not None and self.elapsed_s is not None
            and 0 < self.elapsed_s <= duration_s
            and 0 < self.moving_s <= self.elapsed_s
            and round(self.moving_s / self.elapsed_s, 12) >= 0.98
        )


def _segments(
    row: dict, sport: str, duration_s: float,
) -> Iterator[tuple[str, int, tuple[_Part, ...]]]:
    raw = row.get("avg_power" if sport == "bike" else "distance_km")
    measure = _number(raw)
    if sport != "bike" and measure is not None:
        measure = _number(measure * 1000)
    yield "activity", 0, (_Part(
        _number(row.get("avg_hr")), _number(row.get("max_hr")),
        (_number(row.get("moving_duration_minutes")) or 0) * 60,
        duration_s, measure,
        # RPE допустимо при отсутствии измерения, но не при повреждении числа.
        rpe=row.get("rpe") if raw is None or measure is not None else None,
    ),)
    cache = row.get("intervals")
    if not isinstance(cache, dict) or cache.get("source") not in ("intervals", "garmin"):
        return
    sources = [(cache["source"], cache.get("intervals"))]
    if cache["source"] == "intervals":
        sources.append(("garmin", cache.get("garmin_laps")))
    for provider, laps in sources:
        if not isinstance(laps, list):
            continue
        # Garmin может подставить длительность вместо отсутствующего времени движения.
        prefix = "recorded_" if provider == "garmin" else ""
        previous = None
        for index, lap in enumerate(laps):
            if not isinstance(lap, dict) or not _work_lap(lap.get("intensity_type")):
                previous = None
                continue
            current = _Part(
                _number(lap.get("average_heartrate")), _number(lap.get("max_heartrate")),
                _number(lap.get(prefix + "moving_time")), _number(lap.get(prefix + "elapsed_time")),
                _number(lap.get("average_watts" if sport == "bike" else "distance_meters")),
                _number(lap.get("start_index")),
            )
            yield provider + "_lap", index, (current,)
            # У Intervals.icu start_index не гарантирует секунды.
            if provider == "garmin" and sport != "swim" and previous is not None:
                yield "garmin_test", index, (previous, current)
            previous = current


def _work_lap(label: object) -> bool:
    if label is None:
        return True
    if not isinstance(label, str):
        return False
    kind = label.lower().replace("_", "").replace("-", "").replace(" ", "")
    return kind not in ("rest", "recovery", "warmup", "cooldown")


def _continuous(parts: tuple[_Part, ...], sport: str, duration_s: float) -> bool:
    if not isfinite(duration_s) or not all(p.continuous(duration_s) for p in parts):
        return False
    last = parts[-1]
    if len(parts) == 2:
        first = parts[0]
        return (
            abs(first.moving_s - 600) <= 5 and abs(last.moving_s - 1200) <= 5
            and first.start is not None and first.start >= 0 and last.start is not None
            and isclose(last.start - first.start, first.elapsed_s, rel_tol=0, abs_tol=1e-7)
            and last.start + last.elapsed_s <= duration_s
        )
    if sport == "swim":
        return 1800 <= last.moving_s <= 3600 or (
            600 <= last.moving_s <= 1800 and last.measure is not None and 900 <= last.measure <= 1050
        )
    return 2700 <= last.moving_s <= 3600


def _intensity(
    part: _Part, sport: str, reference: float | None, *, paired: bool,
) -> tuple[str, float] | None:
    if part.rpe is not None and (type(part.rpe) is not int or not 8 <= part.rpe <= 10):
        return None
    if reference is None or reference <= 0 or part.measure is None:
        return ("rpe", part.rpe) if part.rpe is not None else None
    if sport == "bike":
        basis, percent = "power", part.measure * 100 / reference
    else:
        basis, metres = ("pace", 1000) if sport == "run" else ("css", 100)
        percent = part.measure * reference * 100 / (metres * part.moving_s)
    # Убираем шум пересчёта км и минут в метры и секунды на границах диапазона.
    percent = round(percent, 10)
    if 95 <= percent <= (110 if paired else 105):
        return basis, percent
    return None


def _in_window(row: dict, sport: str, as_of: date) -> bool:
    activity_id = row.get("activity_id") if isinstance(row, dict) else None
    if not isinstance(activity_id, str) or not activity_id.strip():
        return False
    if not isinstance(row.get("sport"), str) or normalize_sport_key(row["sport"]) != sport:
        return False
    try:
        day = date.fromisoformat(row.get("date"))
    except (ValueError, TypeError):
        return False
    return day.isoformat() == row["date"] and 1 <= (as_of - day).days <= HISTORY_DAYS


def estimate_lthr(
    rows: Sequence[dict], sport: str, *, as_of: date, reference: float | None,
) -> tuple[dict, list]:
    """Вернуть слот без current/token и закрытые основания в том же порядке.

    Опора — FTP (Вт), пороговый темп (с/км) или CSS (с/100 м) на дату чтения.
    Из канонических записей выбирается один голос в день, максимум пять дней.
    """
    reference = _number(reference)
    activities = {
        row["activity_id"]: row for row in rows
        if sport in ("bike", "run", "swim") and _in_window(row, sport, as_of)
    }
    winners: dict[str, tuple[tuple, dict, dict]] = {}
    has_hr = has_continuous = False
    for activity_id, row in activities.items():
        day = row["date"]
        duration_s = (_number(row.get("duration_minutes")) or 0) * 60
        for source, index, parts in _segments(row, sport, duration_s):
            if not all(p.valid_hr() for p in parts):
                continue
            has_hr = True
            if not _continuous(parts, sport, duration_s):
                continue
            has_continuous = True
            signals = [_intensity(p, sport, reference, paired=len(parts) == 2) for p in parts]
            if None in signals:
                continue
            # 10+20, отдельный круг, сводка. ЧСС не участвует в разрешении ничьих.
            rank = (
                -len(parts), source == "activity", -sum(p.moving_s for p in parts),
                activity_id, index, source,
            )
            if day in winners and rank >= winners[day][0]:
                continue
            basis, intensity = signals[-1]
            observation = {
                "date": day, "source": source, "minutes": parts[-1].moving_s / 60,
                "avg_hr": parts[-1].avg_hr, "basis": basis, "intensity": intensity,
            }
            identity = {
                "activity_id": activity_id, "date": day, "source": source, "index": index,
                "duration_minutes": row["duration_minutes"], "parts": [asdict(p) for p in parts],
            }
            if source == "activity":
                # Сохраняем исходные единицы для проверки свежести до пересчёта.
                field = "avg_power" if sport == "bike" else "distance_km"
                identity[field] = row.get(field)
                identity["moving_duration_minutes"] = row["moving_duration_minutes"]
            winners[day] = rank, observation, identity

    days = sorted(winners, reverse=True)[:5]
    evidence = [winners[d][1] for d in days]
    rates = [item["avg_hr"] for item in evidence]
    spread = round(max(rates) - min(rates), 10) if len(days) >= 2 else None
    status, reason = "insufficient", None
    value = quality = None
    if not activities:
        reason = "no_history"
    elif not has_hr:
        reason = "no_heart_rate"
    elif not has_continuous:
        reason = "no_continuous_effort"
    elif not days:
        reason = "no_intensity"
    elif len(days) < 2:
        reason = "one_day"
    elif (as_of - date.fromisoformat(days[0])).days > 30:
        status, reason = "stale", "too_old"
    elif spread > 6:
        status, reason = "inconsistent", "disagreement"
    else:
        status = "available"
        quality = "limited" if sport == "swim" or len(days) == 2 else "consistent"
        value = floor(median(rates) + 0.5)
    return {
        "status": status, "reason": reason, "value": value, "quality": quality,
        "activity_count": len(activities), "evidence": evidence, "spread_bpm": spread,
    }, [winners[d][2] for d in days]
