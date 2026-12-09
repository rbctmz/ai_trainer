"""Загрузка снимков данных из явно выбранной SQLite."""

from __future__ import annotations

import pandas as pd

from data.database import Database
from services.cache_registry import register_cache_clearer


def _database(db_path: str) -> Database:
    if not db_path or not db_path.strip():
        raise ValueError("db_path must identify a database")
    return Database(db_path)


def _copy_df(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None:
        return pd.DataFrame()
    if isinstance(df, pd.DataFrame):
        return df.copy()
    try:
        return pd.DataFrame(df)
    except Exception:
        return pd.DataFrame()


def load_activities(days: int, db_path: str) -> pd.DataFrame:
    return _copy_df(_database(db_path).get_activities(days))


def load_activities_between(start_date: str, end_date: str, db_path: str) -> pd.DataFrame:
    """Вернуть активности за включительный интервал дат."""
    return _copy_df(pd.DataFrame(_database(db_path).get_activities_between(start_date, end_date)))


def load_hrv(days: int, db_path: str) -> pd.DataFrame:
    return _copy_df(_database(db_path).get_hrv_data(days))


def load_sleep(days: int, db_path: str) -> pd.DataFrame:
    return _copy_df(_database(db_path).get_sleep_data(days))


def load_daily_health(days: int, db_path: str) -> pd.DataFrame:
    return _copy_df(_database(db_path).get_daily_health(days))


def clear_data_caches() -> None:
    """Совместимость с ручной приёмкой до снятия legacy entrypoints."""


register_cache_clearer(clear_data_caches)
