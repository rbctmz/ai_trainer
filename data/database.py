import hashlib
import json
import logging
import math
import re
import sqlite3
from typing import Any, Callable, Mapping

import pandas as pd
from datetime import date, datetime, timedelta, timezone

from data.athlete_profile_store import (
    AthleteProfileStore,
    create_athlete_profile_table,
    ensure_athlete_profile_columns,
)
from data.threshold_override_store import (
    DISCIPLINES,
    ManualThresholdTimeline,
    ThresholdOverrideStore,
    create_manual_threshold_events_table,
)
from data.athlete_feedback_fact_store import (
    AthleteFeedbackFactStore,
    create_athlete_feedback_facts_table,
)
from data import activity_manual_links
from data.activity_store import (
    ACTIVITY_COLUMN_ORDER,
    ActivityStore,
    create_activity_card_tables,
)
from data.subjective_wellness_store import (
    create_subjective_wellness_table, save_subjective_wellness,
)
from models.subjective_wellness import utc_timestamp
from data.data_coverage_store import DataCoverageStore
from data.planning_build_preview_store import create_planning_build_previews_table
from data.planning_cycles import PlanningCycleStore, initialize_cycle_store, reset_cycle_store
from config.settings import Settings
from services.snapshot_runtime import backup_write

logger = logging.getLogger(__name__)


# A version-INDEPENDENT strict `YYYY-MM-DD` shape guard. `date.fromisoformat` alone is
# NOT strict: Python 3.11 accepts basic-ISO `20260723` and ISO-week `2026-W30-4` that
# 3.10 rejects, so the local/CI contract would diverge (#270 review P1 round 2). Match
# the RAW value (no strip) so surrounding whitespace is rejected too; `fromisoformat`
# then does calendar validation (e.g. rejecting `2026-13-45`).
_CURSOR_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_cursor_date(value):
    """Parse a sync-cursor value as a strict `YYYY-MM-DD` calendar date (#270 review P1).

    THE single canonical cursor-value parser — ``services.sync_cursor`` imports this one
    (service → data is the allowed direction) so the DB-write and resolver boundaries can
    never diverge. The cursor is an ISO high-water DATE, never a free string: validating
    it keeps the monotonic ``max`` meaningful (an arbitrary string like ``'garbage'``
    sorts lexicographically ABOVE any real date, which would pin the cursor and
    re-bootstrap 90 days forever). Accepts ``date``/``datetime`` objects and an exact
    ``YYYY-MM-DD`` string (normalized); raises ``ValueError`` for anything else —
    whitespace, basic/week ISO forms, datetime strings, or non-dates.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        raise ValueError("sync cursor value is required (got None)")
    if not isinstance(value, str) or not _CURSOR_DATE_RE.fullmatch(value):
        raise ValueError(
            f"invalid sync cursor {value!r}: expected a strict ISO date 'YYYY-MM-DD' "
            "(no whitespace, no basic/week ISO forms)"
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"invalid sync cursor {value!r}: not a real calendar date"
        ) from exc


def _same_metric_value(current, incoming) -> bool:
    """Numeric-aware comparison for metric updates (issue #557)."""
    if current is None or incoming is None:
        return current is None and incoming is None
    try:
        return float(current) == float(incoming)
    except (TypeError, ValueError):
        return str(current) == str(incoming)


class Database:
    _ACTIVITY_COLUMN_ORDER = ACTIVITY_COLUMN_ORDER

    _ACTIVITY_COLUMN_TYPES = {
        'activity_id': 'TEXT PRIMARY KEY',
        'date': 'DATE',
        'started_at_utc': 'TEXT',
        'sport': 'TEXT',
        'duration_minutes': 'REAL',
        'moving_duration_minutes': 'REAL',
        'distance_km': 'REAL',
        'avg_hr': 'REAL',
        'max_hr': 'REAL',
        'avg_power': 'REAL',
        'max_power': 'REAL',
        'normalized_power': 'REAL',
        'elevation_gain': 'REAL',
        'calories': 'INTEGER',
        'training_effect': 'REAL',
        'anaerobic_effect': 'REAL',
        'activity_name': 'TEXT',
        'description': 'TEXT',
        'garmin_training_load': 'REAL',
        'source_tss': 'REAL',
        'moderate_intensity_minutes': 'REAL',
        'vigorous_intensity_minutes': 'REAL',
        'hr_time_in_zone_1_seconds': 'REAL',
        'hr_time_in_zone_2_seconds': 'REAL',
        'hr_time_in_zone_3_seconds': 'REAL',
        'hr_time_in_zone_4_seconds': 'REAL',
        'hr_time_in_zone_5_seconds': 'REAL',
        'tss_method': 'TEXT',
        'tss': 'REAL',
        'tss_ftp_used': 'REAL',
        'tss_pace_used': 'REAL',
        'started_at_proven': 'INTEGER',
    }

    _TRAINING_STATUS_COLUMN_ORDER = [
        'vo2_max',
        'fitness_age',
        'training_load_7d',
        'training_status',
        'training_readiness',
        'training_readiness_observed_at',
        'recovery_time_hours',
        'load_ratio',
        'training_feedback_code',
        'training_feedback',
        'training_load_chronic',
        'acwr_status',
        'acwr_status_feedback',
        'acwr_percent',
        'training_since_date',
        'fitness_trend',
        'fitness_trend_sport',
        'sport',
        'device_id',
        'last_primary_sync_date',
        'training_balance_feedback_code',
        'training_balance_feedback',
        'monthly_load_aerobic_low',
        'monthly_load_aerobic_low_target_min',
        'monthly_load_aerobic_low_target_max',
        'monthly_load_aerobic_high',
        'monthly_load_aerobic_high_target_min',
        'monthly_load_aerobic_high_target_max',
        'monthly_load_anaerobic',
        'monthly_load_anaerobic_target_min',
        'monthly_load_anaerobic_target_max'
    ]

    # Issue #565: метрика readiness и её дата измерения не откатываются назад
    # по дате наблюдения внутри строки дня синка.
    _READINESS_GUARDED_COLUMNS = frozenset(
        {'training_readiness', 'training_readiness_observed_at'}
    )

    _TRAINING_STATUS_COLUMN_TYPES = {
        'vo2_max': 'REAL',
        'fitness_age': 'REAL',
        'training_load_7d': 'REAL',
        'training_status': 'TEXT',
        'training_readiness': 'REAL',
        # Issue #557 M3: дата измерения readiness из payload (NULL = не подтверждена).
        'training_readiness_observed_at': 'TEXT',
        'recovery_time_hours': 'REAL',
        'load_ratio': 'REAL',
        'training_feedback_code': 'TEXT',
        'training_feedback': 'TEXT',
        'training_load_chronic': 'REAL',
        'acwr_status': 'TEXT',
        'acwr_status_feedback': 'TEXT',
        'acwr_percent': 'REAL',
        'training_since_date': 'TEXT',
        'fitness_trend': 'INTEGER',
        'fitness_trend_sport': 'TEXT',
        'sport': 'TEXT',
        'device_id': 'TEXT',
        'last_primary_sync_date': 'TEXT',
        'training_balance_feedback_code': 'TEXT',
        'training_balance_feedback': 'TEXT',
        'monthly_load_aerobic_low': 'REAL',
        'monthly_load_aerobic_low_target_min': 'REAL',
        'monthly_load_aerobic_low_target_max': 'REAL',
        'monthly_load_aerobic_high': 'REAL',
        'monthly_load_aerobic_high_target_min': 'REAL',
        'monthly_load_aerobic_high_target_max': 'REAL',
        'monthly_load_anaerobic': 'REAL',
        'monthly_load_anaerobic_target_min': 'REAL',
        'monthly_load_anaerobic_target_max': 'REAL'
    }

    # Provenance column owned by each arbitrated health metric (issue #557).
    _HEALTH_PROVENANCE_COLUMNS = {
        'resting_hr': 'resting_hr_observed_at',
    }

    _DAILY_HEALTH_COLUMN_TYPES = {
        'resting_hr': 'INTEGER',
        'resting_hr_source': "TEXT DEFAULT 'legacy_unknown'",
        # Issue #557 M3: дата измерения RHR из payload (NULL = не подтверждена).
        'resting_hr_observed_at': 'TEXT',
        'steps': 'INTEGER',
        'steps_source': "TEXT DEFAULT 'legacy_unknown'",
        'floors_climbed': 'INTEGER',
        'calories_active': 'INTEGER',
        'calories_bmr': 'INTEGER',
        'distance_meters': 'INTEGER',
        'active_minutes': 'INTEGER',
        'intensity_minutes': 'INTEGER',
        'respiration_avg': 'REAL',
        'respiration_min': 'REAL',
        'respiration_max': 'REAL',
        'spo2_avg': 'REAL',
        'spo2_min': 'REAL',
        'skin_temperature_avg': 'REAL',
    }

    _SLEEP_COLUMN_TYPES = {
        'awake_sleep_minutes': 'REAL',
        'total_sleep_source': "TEXT DEFAULT 'legacy_unknown'",
        'sleep_score_source': "TEXT DEFAULT 'legacy_unknown'",
        'sleep_efficiency_source': "TEXT DEFAULT 'legacy_unknown'",
        # Issue #557 M3: дата измерения сна из payload, отдельно по метрике —
        # provenance обязана ехать вместе с принятым значением (NULL = неизвестна).
        'sleep_score_observed_at': 'TEXT',
        'total_sleep_observed_at': 'TEXT',
    }

    _HRV_COLUMN_TYPES = {
        'rmssd_source': "TEXT DEFAULT 'legacy_unknown'",
        # Issue #557 M3: дата измерения HRV из payload (NULL = не подтверждена).
        'rmssd_observed_at': 'TEXT',
    }

    _COACH_DECISION_COLUMN_TYPES = {
        'metrics_window_days': 'INTEGER',
        'as_of_date': 'TEXT',
        'decision_event_id': 'TEXT',
        'narrative_gate_outcome': 'TEXT',
        'narrative_gate_reason_codes_json': 'TEXT',
        'narrative_gate_rule_version': 'TEXT',
        'narrative_evidence_version': 'TEXT',
        'narrative_evidence_fingerprint': 'TEXT',
        # Agent Log v2 (issue #501): additive explainability metadata. Nullable
        # TEXT; NULL == not captured (legacy rows), never a fabricated value.
        'trigger': 'TEXT',
        'trigger_source': 'TEXT',
        'scope': 'TEXT',
        'outcome': 'TEXT',
        'revisit_at': 'TEXT',
        'revisit_reason': 'TEXT',
    }

    _COACH_PROPOSAL_COLUMN_TYPES = {
        'source': 'TEXT',
        'source_key': 'TEXT',
        'active_key': 'TEXT',
        'decision_event_id': 'TEXT',
        'base_checkpoint_id': 'INTEGER',
        'applied_checkpoint_id': 'INTEGER',
        'rollback_checkpoint_id': 'INTEGER',
    }

    def __init__(self, db_path=None, *, initialize: bool = True):
        self.db_path = db_path or Settings.runtime_database_path(prepare=initialize)
        if initialize:
            self.init_tables()

    def _connect(self) -> sqlite3.Connection:
        """Open one SQLite connection with the unified TD-003 policy.

        ``timeout=30`` (Python-level busy wait) plus ``PRAGMA busy_timeout=30000``
        bound lock contention instead of failing immediately, and
        ``PRAGMA journal_mode=WAL`` gives concurrent readers a consistent
        snapshot without blocking the writer. WAL mode persists in the database
        file and is idempotent to set.
        """
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            conn.close()
            raise
        return conn

    
    @staticmethod
    def clean_value(value):
        """Преобразование значения в тип, поддерживаемый SQLite"""
        import pandas as pd
        import numpy as np
        from datetime import date, datetime
        
        if pd.isna(value) or value is None:
            return None
        elif isinstance(value, (date, datetime)):
            # Преобразуем дату в строку формата YYYY-MM-DD
            return value.strftime('%Y-%m-%d') if hasattr(value, 'strftime') else str(value)
        elif isinstance(value, (np.integer, np.int64, np.int32)):
            return int(value)
        elif isinstance(value, (np.floating, np.float64, np.float32)):
            return float(value)
        elif isinstance(value, (int, float, str)):
            return value
        else:
            return str(value)

    @staticmethod
    def _cutoff_date(days):
        """Return YYYY-MM-DD cutoff for recent-data queries."""
        return (datetime.now() - timedelta(days=float(days))).strftime('%Y-%m-%d')
    
    def init_tables(self):
        """Создание таблиц БД"""
        conn = self._connect()
        
        # Таблица активностей
        conn.execute('''
            CREATE TABLE IF NOT EXISTS activities (
                activity_id TEXT PRIMARY KEY,
                date DATE,
                started_at_utc TEXT,
                sport TEXT,
                duration_minutes REAL,
                moving_duration_minutes REAL,
                distance_km REAL,
                avg_hr REAL,
                max_hr REAL,
                avg_power REAL,
                max_power REAL,
                normalized_power REAL,
                elevation_gain REAL,
                calories INTEGER,
                training_effect REAL,
                anaerobic_effect REAL,
                activity_name TEXT,
                description TEXT,
                garmin_training_load REAL,
                source_tss REAL,
                moderate_intensity_minutes REAL,
                vigorous_intensity_minutes REAL,
                hr_time_in_zone_1_seconds REAL,
                hr_time_in_zone_2_seconds REAL,
                hr_time_in_zone_3_seconds REAL,
                hr_time_in_zone_4_seconds REAL,
                hr_time_in_zone_5_seconds REAL,
                tss_method TEXT,
                tss REAL,
                tss_ftp_used REAL,
                tss_pace_used REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица HRV данных
        # recovery_score = пиковое значение Body Battery за день (см.
        # services/sync.py:_peak_body_battery), а не снимок на момент синка.
        # Строки, записанные до этого фикса, могут быть смесью утренних и
        # вечерних снимков -- не считать их надёжным временным рядом задним
        # числом без пересчёта из сырого bodyBatteryValuesArray.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS hrv_data (
                date DATE PRIMARY KEY,
                rmssd REAL,
                rmssd_source TEXT DEFAULT 'legacy_unknown',
                rmssd_observed_at TEXT,
                stress_score REAL,
                recovery_score REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица настроек пользователя
        conn.execute('''
            CREATE TABLE IF NOT EXISTS user_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Athlete profile (FTP/вес/LTHR/беговой и плавательный threshold pace),
        # синкается из intervals.icu вместо статичных env-переменных (issue
        # #102, #308, #362). Append-only: каждый sync добавляет новую строку,
        # get_athlete_profile() читает последнюю. DDL/миграция/CRUD вынесены в
        # data/athlete_profile_store.py (TD-006, #371).
        create_athlete_profile_table(conn)
        # #887: журнал ручных порогов (append-only set/reset), отделен от
        # импортированного снимка athlete_profile.
        create_manual_threshold_events_table(conn)
        create_subjective_wellness_table(conn)

        # Таблица данных сна
        conn.execute('''
            CREATE TABLE IF NOT EXISTS sleep_data (
                date DATE PRIMARY KEY,
                total_sleep_minutes INTEGER,
                deep_sleep_minutes INTEGER,
                light_sleep_minutes INTEGER,
                rem_sleep_minutes INTEGER,
                awakenings_count INTEGER,
                sleep_score REAL,
                bedtime TEXT,
                wakeup_time TEXT,
                sleep_efficiency REAL,
                awake_sleep_minutes REAL,
                total_sleep_source TEXT DEFAULT 'legacy_unknown',
                sleep_score_source TEXT DEFAULT 'legacy_unknown',
                sleep_efficiency_source TEXT DEFAULT 'legacy_unknown',
                sleep_score_observed_at TEXT,
                total_sleep_observed_at TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица ежедневных показателей здоровья
        conn.execute('''
            CREATE TABLE IF NOT EXISTS daily_health (
                date DATE PRIMARY KEY,
                resting_hr INTEGER,
                resting_hr_source TEXT DEFAULT 'legacy_unknown',
                resting_hr_observed_at TEXT,
                steps INTEGER,
                steps_source TEXT DEFAULT 'legacy_unknown',
                floors_climbed INTEGER,
                calories_active INTEGER,
                calories_bmr INTEGER,
                distance_meters INTEGER,
                active_minutes INTEGER,
                intensity_minutes INTEGER,
                respiration_avg REAL,
                respiration_min REAL,
                respiration_max REAL,
                spo2_avg REAL,
                spo2_min REAL,
                skin_temperature_avg REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица статуса тренированности
        conn.execute('''
            CREATE TABLE IF NOT EXISTS training_status (
                date DATE PRIMARY KEY,
                vo2_max REAL,
                fitness_age REAL,
                training_load_7d REAL,
                training_status TEXT,
                training_readiness REAL,
                training_readiness_observed_at TEXT,
                recovery_time_hours REAL,
                load_ratio REAL,
                training_feedback_code TEXT,
                training_feedback TEXT,
                training_load_chronic REAL,
                acwr_status TEXT,
                acwr_status_feedback TEXT,
                acwr_percent REAL,
                training_since_date TEXT,
                fitness_trend INTEGER,
                fitness_trend_sport TEXT,
                sport TEXT,
                device_id TEXT,
                last_primary_sync_date TEXT,
                training_balance_feedback_code TEXT,
                training_balance_feedback TEXT,
                monthly_load_aerobic_low REAL,
                monthly_load_aerobic_low_target_min REAL,
                monthly_load_aerobic_low_target_max REAL,
                monthly_load_aerobic_high REAL,
                monthly_load_aerobic_high_target_min REAL,
                monthly_load_aerobic_high_target_max REAL,
                monthly_load_anaerobic REAL,
                monthly_load_anaerobic_target_min REAL,
                monthly_load_anaerobic_target_max REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        conn.execute('''
            CREATE TABLE IF NOT EXISTS planning_checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_type TEXT,
                distance TEXT,
                weeks_to_race INTEGER,
                checkpoint_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        create_activity_card_tables(conn)

        conn.execute('''
            CREATE TABLE IF NOT EXISTS coach_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                decision_type TEXT NOT NULL,
                reason TEXT NOT NULL,
                workout_id TEXT,
                chat_id TEXT,
                message_id TEXT,
                metrics_window_days INTEGER,
                as_of_date TEXT,
                decision_event_id TEXT,
                narrative_gate_outcome TEXT,
                narrative_gate_reason_codes_json TEXT,
                narrative_gate_rule_version TEXT,
                narrative_evidence_version TEXT,
                narrative_evidence_fingerprint TEXT,
                trigger TEXT,
                trigger_source TEXT,
                scope TEXT,
                outcome TEXT,
                revisit_at TEXT,
                revisit_reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS coach_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                params_json TEXT NOT NULL,
                preview_json TEXT NOT NULL,
                result_json TEXT,
                error TEXT,
                chat_id TEXT,
                message_id TEXT,
                resolved_at TEXT,
                source TEXT,
                source_key TEXT,
                active_key TEXT,
                decision_event_id TEXT,
                base_checkpoint_id INTEGER,
                applied_checkpoint_id INTEGER,
                rollback_checkpoint_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Immutable provider-delivery evidence. Proposal result_json remains a
        # backward-compatible source for historical recovery sends, but it
        # cannot represent manual delivery and can be replaced on rollback.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS intervals_plan_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                source TEXT NOT NULL,
                checkpoint_id INTEGER,
                dates_json TEXT NOT NULL,
                status TEXT NOT NULL,
                provider_event_ids_json TEXT NOT NULL,
                desired_count INTEGER NOT NULL DEFAULT 0,
                executable_count INTEGER NOT NULL DEFAULT 0,
                calendar_only_count INTEGER NOT NULL DEFAULT 0,
                target_mismatch_count INTEGER NOT NULL DEFAULT 0,
                deleted_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                retryable INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS recovery_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                date TEXT NOT NULL,
                outcome TEXT NOT NULL,
                reason TEXT NOT NULL,
                report_json TEXT NOT NULL,
                plan_checkpoint_id INTEGER,
                proposal_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Mutable pointer to the latest complete evaluation for one immutable
        # planning checkpoint. Content-identical recovery_decisions stay
        # deduplicated, while revision preserves A -> silence -> A recency.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS recovery_evidence_heads (
                plan_checkpoint_id INTEGER PRIMARY KEY,
                revision INTEGER NOT NULL,
                fingerprint TEXT NOT NULL,
                outcome TEXT NOT NULL,
                decision_id INTEGER,
                updated_at TEXT NOT NULL
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS session_quality_predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                rule_version TEXT NOT NULL,
                target_date TEXT NOT NULL,
                plan_checkpoint_id INTEGER NOT NULL,
                plan_session_index INTEGER NOT NULL,
                planned_role TEXT NOT NULL,
                planned_sport TEXT NOT NULL,
                planned_tss REAL NOT NULL,
                planned_duration_minutes INTEGER,
                prediction_pct INTEGER NOT NULL,
                prediction_band TEXT NOT NULL,
                input_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                recovery_decision_id INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                plan_adherence TEXT,
                quality_rating_1_5 INTEGER,
                quality_outcome TEXT,
                actual_activity_ids_json TEXT,
                actual_snapshot_json TEXT,
                unscored_reason TEXT,
                brier_score REAL,
                resolved_at TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS plan_actual_matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes_match_id INTEGER,
                session_id TEXT,
                base_checkpoint_id INTEGER NOT NULL,
                session_date TEXT NOT NULL,
                match_status TEXT NOT NULL,
                match_method TEXT NOT NULL,
                confidence REAL NOT NULL,
                planned_snapshot_json TEXT NOT NULL,
                actual_activity_ids_json TEXT NOT NULL,
                actual_snapshot_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS session_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes_feedback_id INTEGER,
                session_id TEXT NOT NULL,
                parent_session_id TEXT,
                match_revision_id INTEGER,
                match_snapshot_json TEXT NOT NULL,
                actual_activity_ids_json TEXT NOT NULL,
                completion_status TEXT NOT NULL,
                completion_pct REAL,
                completion_pct_source TEXT,
                session_rpe_1_10 INTEGER,
                quality_rating_1_5 INTEGER,
                note TEXT,
                source TEXT NOT NULL,
                session_end_at_utc TEXT,
                session_end_provenance TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                rule_version TEXT NOT NULL,
                submitted_at TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS session_feedback_prompt_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                session_id TEXT NOT NULL,
                prompt_fingerprint TEXT,
                event TEXT NOT NULL,
                reason TEXT,
                source TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # M0 durable athlete-entered feedback fact. This is an append-only
        # provenance projection of new session_feedback revisions; it is not a
        # TSS/planning input and deliberately has no historical backfill.
        create_athlete_feedback_facts_table(conn)

        conn.execute('''
            CREATE TABLE IF NOT EXISTS session_quality_evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes_evaluation_id INTEGER,
                prediction_id INTEGER NOT NULL,
                prediction_target_key TEXT NOT NULL,
                feedback_id INTEGER NOT NULL,
                match_revision_id INTEGER,
                status TEXT NOT NULL,
                plan_adherence TEXT,
                quality_rating_1_5 INTEGER,
                quality_outcome TEXT,
                unscored_reason TEXT,
                brier_score REAL,
                evidence_json TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS readiness_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes_snapshot_id INTEGER,
                capture_mode TEXT NOT NULL,
                local_date TEXT NOT NULL,
                athlete_timezone TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                capture_run_id TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                score REAL,
                status TEXT NOT NULL,
                confidence REAL NOT NULL,
                as_of_date TEXT NOT NULL,
                is_provisional INTEGER NOT NULL,
                source_completeness REAL NOT NULL,
                stale INTEGER NOT NULL,
                eligibility_status TEXT NOT NULL,
                eligibility_reasons_json TEXT NOT NULL,
                factors_json TEXT NOT NULL,
                drivers_json TEXT NOT NULL,
                missing_inputs_json TEXT NOT NULL,
                tsb_json TEXT NOT NULL,
                provenance_json TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS recovery_episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                target_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes_episode_id INTEGER,
                session_id TEXT NOT NULL,
                plan_checkpoint_id INTEGER,
                match_revision_id INTEGER,
                feedback_id INTEGER,
                session_date TEXT NOT NULL,
                iso_week TEXT,
                capture_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                template_id TEXT,
                stimulus_family TEXT,
                sport TEXT,
                role TEXT,
                phase TEXT,
                actual_tss REAL,
                load_bucket TEXT,
                adherence TEXT,
                rpe_band TEXT,
                pre_snapshot_id INTEGER,
                d1_snapshot_id INTEGER,
                d2_snapshot_id INTEGER,
                d3_snapshot_id INTEGER,
                exclusion_reasons_json TEXT NOT NULL,
                planned_json TEXT NOT NULL,
                actual_json TEXT NOT NULL,
                feedback_json TEXT NOT NULL,
                outcome_json TEXT NOT NULL,
                confounders_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(target_key, revision)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS coach_constraints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                source TEXT NOT NULL,
                note TEXT,
                plan_id TEXT,
                session_id TEXT,
                metadata_json TEXT,
                resolved_at TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                sport TEXT
            )
        ''')
        # ADR-0008 (#269): multi-source activity ingestion. One canonical activity
        # (activity_id) may carry provider links from BOTH Garmin and Intervals;
        # provider_tss lives per-link (native loads differ per source); match_status
        # is the data home for fail-closed "flag for review". Additive, non-destructive.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS activity_provider_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_activity_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_activity_id TEXT NOT NULL,
                external_provider TEXT,
                external_id TEXT,
                provider_tss REAL,
                provider_payload TEXT,
                match_status TEXT NOT NULL DEFAULT 'unmatched',
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(provider, provider_activity_id),
                CHECK (match_status IN ('matched', 'ambiguous', 'unmatched')),
                CHECK (
                    (external_id IS NULL AND external_provider IS NULL)
                    OR (external_id IS NOT NULL AND external_provider IS NOT NULL)
                )
            )
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_activity_provider_links_canonical
            ON activity_provider_links(canonical_activity_id)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_activity_provider_links_external
            ON activity_provider_links(external_provider, external_id)
            WHERE external_id IS NOT NULL
        ''')
        activity_manual_links.initialize(conn)
        from data.run_prescription_store import initialize as initialize_run_prescriptions
        initialize_run_prescriptions(conn)
        from data.swim_program_store import initialize as initialize_swim_programs
        initialize_swim_programs(conn)
        from data.swim_exercise_store import initialize as initialize_swim_exercises
        initialize_swim_exercises(conn)
        from data.swim_import_store import initialize as initialize_swim_imports
        initialize_swim_imports(conn)
        from data.swim_calendar_store import initialize as initialize_swim_calendar
        initialize_swim_calendar(conn)
        from data.swim_delivery_store import initialize as initialize_swim_delivery
        initialize_swim_delivery(conn)
        # M1 (#270): persistent per-provider / per-domain sync cursor. cursor_value is
        # the ISO-date HIGH-WATER boundary of the window a provider has fully, cleanly
        # processed (NOT the last activity's date). Advanced only after a whole
        # successful batch, monotonically (services.sync_cursor.run_windowed_sync).
        # Additive, non-destructive.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS sync_cursors (
                provider TEXT NOT NULL,
                domain TEXT NOT NULL,
                cursor_value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (provider, domain)
            )
        ''')
        # #444 S1: shadow bike power+HR quality pairs — derived features only
        # (no raw series, policy #390). Best-effort upsert per activity_id.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS bike_hr_quality_pairs (
                activity_id TEXT PRIMARY KEY,
                date TEXT NOT NULL,
                sport TEXT,
                moving_minutes REAL,
                avg_hr REAL,
                normalized_power REAL,
                avg_power REAL,
                hr_zone_minutes_z1 REAL,
                hr_zone_minutes_z2 REAL,
                hr_zone_minutes_z3 REAL,
                hr_zone_minutes_z4 REAL,
                hr_zone_minutes_z5 REAL,
                ftp_on_date REAL,
                ftp_verified INTEGER NOT NULL DEFAULT 0,
                rhr REAL,
                lthr REAL,
                zone_coverage_pct REAL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        self._ensure_activity_columns(conn)
        ensure_athlete_profile_columns(conn)
        self._repair_legacy_activity_tss(conn)
        self._ensure_hrv_columns(conn)
        self._ensure_sleep_columns(conn)
        self._ensure_daily_health_columns(conn)
        self._ensure_training_status_columns(conn)
        self._ensure_coach_decision_columns(conn)
        self._ensure_coach_proposal_columns(conn)
        self._ensure_session_feedback_prompt_columns(conn)
        self._ensure_coach_constraint_columns(conn)
        conn.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_coach_proposals_source_key
            ON coach_proposals(source_key)
            WHERE source_key IS NOT NULL
        ''')
        conn.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_coach_proposals_active_key
            ON coach_proposals(active_key)
            WHERE active_key IS NOT NULL AND status IN ('pending', 'applying')
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_quality_target
            ON session_quality_predictions(target_key, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_quality_status
            ON session_quality_predictions(status, target_date)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_plan_actual_matches_target
            ON plan_actual_matches(target_key, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_plan_actual_matches_date
            ON plan_actual_matches(session_date, match_status)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_feedback_target
            ON session_feedback(target_key, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_feedback_session
            ON session_feedback(session_id, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_feedback_prompt_session
            ON session_feedback_prompt_events(session_id, created_at)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_session_quality_evaluation_prediction
            ON session_quality_evaluations(prediction_id, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_readiness_snapshot_target
            ON readiness_snapshots(target_key, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_readiness_snapshot_anchor
            ON readiness_snapshots(capture_mode, local_date, observed_at_utc)
        ''')
        conn.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_readiness_snapshot_capture_run
            ON readiness_snapshots(capture_mode, capture_run_id)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_recovery_episode_target
            ON recovery_episodes(target_key, revision)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_recovery_episode_projection
            ON recovery_episodes(capture_mode, status, session_date)
        ''')
        create_planning_build_previews_table(conn)
        conn.commit()
        # Existing column migrations commit internally. Cycle import owns one
        # separate writer transaction, including its additive columns and flag.
        try:
            conn.execute("BEGIN IMMEDIATE")
            initialize_cycle_store(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_activity_columns(self, conn: sqlite3.Connection) -> None:
        """Добавление недостающих колонок в таблицу activities (для обратной совместимости)."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(activities)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'activities', self._ACTIVITY_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    @staticmethod
    def _ensure_session_feedback_prompt_columns(conn: sqlite3.Connection) -> None:
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(session_feedback_prompt_events)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        if "prompt_fingerprint" not in existing_columns:
            try:
                cursor.execute(
                    "ALTER TABLE session_feedback_prompt_events "
                    "ADD COLUMN prompt_fingerprint TEXT"
                )
            except sqlite3.OperationalError as exc:
                # Two API/test processes can initialize the same SQLite file at
                # once. If the other process won the migration race, the schema
                # is already in the desired state and initialization remains
                # idempotent. Do not swallow unrelated migration failures.
                if "duplicate column name" not in str(exc).lower():
                    raise
        conn.commit()

    @classmethod
    def _ensure_coach_constraint_columns(cls, conn: sqlite3.Connection) -> None:
        """Issue #473: scoped (per-sport) coach constraints — nullable scope column."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(coach_constraints)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        if "sport" not in existing_columns:
            try:
                cursor.execute("ALTER TABLE coach_constraints ADD COLUMN sport TEXT")
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
        conn.commit()

    @staticmethod
    def _numeric_equal(left, right, digits: int = 1) -> bool:
        if left is None and right is None:
            return True
        if left is None or right is None:
            return False
        try:
            return round(float(left), digits) == round(float(right), digits)
        except (TypeError, ValueError):
            return left == right

    def _repair_legacy_activity_tss(self, conn: sqlite3.Connection) -> None:
        """Пересчитывает сохраненный activity TSS по текущим resolver-правилам.

        Для вело-строк с мощностью FTP берётся по дате активности из
        append-only истории athlete_profile (#451): смена FTP не переписывает
        прошлые TSS молча.
        """
        from data.data_processor import (
            ActivityProcessor,
            resolve_activity_lthr,
            resolve_activity_proven_instant,
            resolve_auto_threshold,
            resolve_ftp_for_activity,
        )

        from utils.product_semantics import normalize_sport_key

        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT *
            FROM activities
            '''
        )
        rows = cursor.fetchall()
        if not rows:
            return

        profile_store = AthleteProfileStore(conn, self.clean_value)
        ftp_history = profile_store.ftp_history()
        ftp_timeline = profile_store.ftp_timeline()

        # #887 D7: the repair fallback base excludes the manual layer.
        # resolve_athlete_tss_profile is manual-aware since M1; using it here
        # would backfill today's manual FTP into historical rows on reopen.
        profile_snapshot = profile_store.get() or {}
        ftp = resolve_auto_threshold(self, "ftp", profile=profile_snapshot)["value"]
        swim_css = profile_snapshot.get("swim_threshold_pace_seconds_per_100m")

        # Parse each history once. Opening the database must not open another
        # connection per activity or substitute today's override for an older one.
        journal = ThresholdOverrideStore(conn)
        ftp_manual = ManualThresholdTimeline(journal.history("ftp", "bike"))
        lthr_timelines = {
            sport: ManualThresholdTimeline(journal.history("lthr", sport))
            for sport in DISCIPLINES
        }

        # #887 R2 остаток: pairs written by pre-provenance code may carry
        # ftp_verified=1 from an invented midnight. Re-derive the flag (and
        # ftp_on_date) for existing pairs during this same repair pass so
        # the first read after upgrade is already correct — no re-sync.
        existing_pairs = {}
        try:
            for pair_row in conn.execute(
                "SELECT activity_id, ftp_on_date, ftp_verified, lthr "
                "FROM bike_hr_quality_pairs"
            ):
                if pair_row[0] is not None:
                    existing_pairs[str(pair_row[0])] = (pair_row[1], pair_row[2], pair_row[3])
        except sqlite3.OperationalError:
            existing_pairs = {}

        for row in rows:
            activity = dict(row)
            row_ftp = ftp
            proven_instant = resolve_activity_proven_instant(
                activity.get("started_at_utc"),
                activity.get("started_at_proven"),
            )
            manual_value = ftp_manual.value_at(proven_instant)
            dated_ftp = None
            dated_verified = False
            if manual_value is not None:
                row_ftp = manual_value
            elif ftp_history:
                try:
                    activity_date = datetime.strptime(
                        str(activity.get("date"))[:10], "%Y-%m-%d"
                    ).date()
                except (TypeError, ValueError):
                    activity_date = None
                if activity_date is not None:
                    dated_ftp, dated_verified = resolve_ftp_for_activity(
                        ftp_history,
                        ftp_timeline,
                        activity_date,
                        activity_started_at_utc=proven_instant,
                    )
                    row_ftp = dated_ftp or ftp
            sport = normalize_sport_key(activity.get("sport"))
            row_lthr = resolve_activity_lthr(
                self, sport, profile=profile_snapshot, proven_instant=proven_instant,
                timeline=lthr_timelines[sport],
            ) if sport in lthr_timelines else None
            resolved = ActivityProcessor.resolve_tss(
                activity,
                ftp=row_ftp,
                lthr=row_lthr["value"] if row_lthr else None,
                swim_threshold_pace_seconds_per_100m=swim_css,
            )
            # We have no dated import history for LTHR. A newer profile or a
            # change from scalar to sport-specific auto values must not revalue
            # an already computed HR load. Missing TSS and better methods (power,
            # zones or CSS) still take the normal repair path.
            saved = activity.get("tss")
            if (
                row_lthr and row_lthr["source"] != "manual"
                and resolved["tss_method"] == activity.get("tss_method") == f"hr_tss_{sport}"
                and isinstance(saved, (int, float)) and math.isfinite(saved) and saved > 0
            ):
                resolved["tss"] = saved
            # Pair provenance maintenance (independent of the TSS update
            # below): only existing pairs, only when the derivation moved.
            activity_id = activity.get("activity_id")
            pair_key = str(activity_id) if activity_id is not None else None
            if pair_key is not None and pair_key in existing_pairs:
                if manual_value is not None:
                    expected_ftp, expected_verified = manual_value, 1
                else:
                    expected_ftp = dated_ftp
                    expected_verified = 1 if dated_verified else 0
                stored_ftp, stored_verified, stored_lthr = existing_pairs[pair_key]
                expected_lthr = stored_lthr
                if sport == "bike" and row_lthr and (
                    row_lthr["source"] == "manual" or stored_lthr is None
                ):
                    expected_lthr = row_lthr["value"]
                if not (
                    self._numeric_equal(stored_ftp, expected_ftp)
                    and int(stored_verified or 0) == expected_verified
                    and stored_lthr == expected_lthr
                ):
                    cursor.execute(
                        "UPDATE bike_hr_quality_pairs "
                        "SET ftp_on_date = ?, ftp_verified = ?, lthr = ? "
                        "WHERE activity_id = ?",
                        (
                            self.clean_value(expected_ftp),
                            expected_verified,
                            self.clean_value(expected_lthr),
                            pair_key,
                        ),
                    )
                    existing_pairs[pair_key] = (expected_ftp, expected_verified, expected_lthr)
            needs_update = (
                not self._numeric_equal(activity.get('tss'), resolved['tss'])
                or activity.get('tss_method') != resolved['tss_method']
                or not self._numeric_equal(activity.get('source_tss'), resolved['source_tss'])
                or not self._numeric_equal(
                    activity.get('garmin_training_load'),
                    resolved['garmin_training_load'],
                )
                or not self._numeric_equal(activity.get('tss_ftp_used'), resolved['tss_ftp_used'])
                or not self._numeric_equal(activity.get('tss_pace_used'), resolved['tss_pace_used'])
            )
            if not needs_update:
                continue

            cursor.execute(
                '''
                UPDATE activities
                SET tss = ?,
                    tss_method = ?,
                    source_tss = ?,
                    garmin_training_load = ?,
                    tss_ftp_used = ?,
                    tss_pace_used = ?
                WHERE activity_id = ?
                ''',
                (
                    self.clean_value(resolved['tss']),
                    self.clean_value(resolved['tss_method']),
                    self.clean_value(resolved['source_tss']),
                    self.clean_value(resolved['garmin_training_load']),
                    self.clean_value(resolved['tss_ftp_used']),
                    self.clean_value(resolved['tss_pace_used']),
                    self.clean_value(activity.get('activity_id')),
                ),
            )
        conn.commit()
    
    def _ensure_training_status_columns(self, conn: sqlite3.Connection) -> None:
        """Добавление недостающих колонок в таблицу training_status (для обратной совместимости)."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(training_status)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'training_status', self._TRAINING_STATUS_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    def _ensure_daily_health_columns(self, conn: sqlite3.Connection) -> None:
        """Добавление недостающих колонок daily_health для новых Garmin wellness сигналов."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(daily_health)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'daily_health', self._DAILY_HEALTH_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    def _ensure_hrv_columns(self, conn: sqlite3.Connection) -> None:
        """Add per-metric HRV provenance without rewriting legacy values."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(hrv_data)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'hrv_data', self._HRV_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    @staticmethod
    def _add_missing_columns(cursor, table, column_types, existing_columns):
        """ALTER ADD COLUMN with duplicate-column tolerance (issue #557 review P2).

        Two initializers can read the column list before either commits, so the
        loser of that race must not abort startup with `duplicate column name`.
        """
        for column, column_type in column_types.items():
            if column in existing_columns:
                continue
            try:
                cursor.execute(f'ALTER TABLE {table} ADD COLUMN {column} {column_type}')
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
        return None

    def _ensure_sleep_columns(self, conn: sqlite3.Connection) -> None:
        """Add provenance columns without rewriting legacy sleep metrics."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(sleep_data)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'sleep_data', self._SLEEP_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    @staticmethod
    def _observation_provenance_update(
        *, incoming_observed, incoming_value, stored_value
    ):
        """Fail-closed provenance decision for one metric update (issue #557).

        Returns ``(write, value)``. A dated update always writes the incoming
        date; an undated update keeps the stored date only when the value did
        not change; an undated *changed* value clears provenance, because the old
        date is not evidence for the new measurement.
        """
        if incoming_observed:
            return True, incoming_observed
        if _same_metric_value(stored_value, incoming_value):
            return False, None
        return True, None

    def _ensure_coach_decision_columns(self, conn: sqlite3.Connection) -> None:
        """Добавление недостающих колонок coach_decisions для audit metadata."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(coach_decisions)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'coach_decisions', self._COACH_DECISION_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    def _ensure_coach_proposal_columns(self, conn: sqlite3.Connection) -> None:
        """Добавление provenance-колонок proposal для идемпотентных agent actions."""
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(coach_proposals)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        self._add_missing_columns(
            cursor, 'coach_proposals', self._COACH_PROPOSAL_COLUMN_TYPES, existing_columns
        )
        conn.commit()

    @staticmethod
    def _json_value(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)

    @staticmethod
    def _optional_int(value):
        """Return an integer lineage id or None without treating zero as absent."""
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _json_load(value, fallback):
        if value is None:
            return fallback
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return fallback
        return parsed

    @backup_write
    def save_readiness_snapshot(self, payload):
        """Atomically append or idempotently return a readiness revision."""
        required = {
            'fingerprint', 'target_key', 'capture_mode', 'local_date',
            'athlete_timezone', 'observed_at_utc', 'capture_run_id',
            'rule_version', 'status', 'confidence', 'as_of_date',
            'eligibility_status',
        }
        missing = sorted(required - set(payload or {}))
        if missing:
            raise ValueError(f"missing readiness snapshot fields: {missing}")
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute(
                'SELECT * FROM readiness_snapshots WHERE fingerprint = ?',
                (str(payload['fingerprint']),),
            ).fetchone()
            if existing is not None:
                conn.commit()
                return {'snapshot': self._deserialize_readiness_snapshot(existing), 'created': False}
            previous = conn.execute(
                '''
                SELECT id, revision FROM readiness_snapshots
                WHERE target_key = ? ORDER BY revision DESC, id DESC LIMIT 1
                ''',
                (str(payload['target_key']),),
            ).fetchone()
            revision = int(previous['revision']) + 1 if previous else 1
            columns = (
                'fingerprint', 'target_key', 'revision', 'supersedes_snapshot_id',
                'capture_mode', 'local_date', 'athlete_timezone', 'observed_at_utc',
                'capture_run_id', 'rule_version', 'score', 'status', 'confidence',
                'as_of_date', 'is_provisional', 'source_completeness', 'stale',
                'eligibility_status', 'eligibility_reasons_json', 'factors_json',
                'drivers_json', 'missing_inputs_json', 'tsb_json', 'provenance_json',
                'snapshot_json',
            )
            values = (
                str(payload['fingerprint']), str(payload['target_key']), revision,
                int(previous['id']) if previous else None, str(payload['capture_mode']),
                str(payload['local_date']), str(payload['athlete_timezone']),
                str(payload['observed_at_utc']), str(payload['capture_run_id']),
                str(payload['rule_version']), payload.get('score'), str(payload['status']),
                float(payload.get('confidence') or 0.0), str(payload['as_of_date']),
                int(bool(payload.get('is_provisional'))),
                float(payload.get('source_completeness') or 0.0),
                int(bool(payload.get('stale'))), str(payload['eligibility_status']),
                self._json_value(payload.get('eligibility_reasons') or []),
                self._json_value(payload.get('factors') or []),
                self._json_value(payload.get('drivers') or []),
                self._json_value(payload.get('missing_inputs') or []),
                self._json_value(payload.get('tsb') or {}),
                self._json_value(payload.get('provenance') or {}),
                self._json_value(payload.get('snapshot') or {}),
            )
            placeholders = ', '.join('?' for _ in columns)
            cursor = conn.execute(
                f"INSERT INTO readiness_snapshots ({', '.join(columns)}) VALUES ({placeholders})",
                values,
            )
            row = conn.execute(
                'SELECT * FROM readiness_snapshots WHERE id = ?', (int(cursor.lastrowid),)
            ).fetchone()
            conn.commit()
            return {'snapshot': self._deserialize_readiness_snapshot(row), 'created': True}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_readiness_snapshot_history(self, target_key):
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            '''SELECT * FROM readiness_snapshots
               WHERE target_key = ? ORDER BY revision, id''',
            (str(target_key),),
        ).fetchall()
        conn.close()
        return [self._deserialize_readiness_snapshot(row) for row in rows]

    def get_readiness_snapshots(self, *, capture_mode=None, local_date=None):
        clauses, params = [], []
        if capture_mode is not None:
            clauses.append('capture_mode = ?')
            params.append(str(capture_mode))
        if local_date is not None:
            clauses.append('local_date = ?')
            params.append(str(local_date))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f'''SELECT * FROM readiness_snapshots {where}
                ORDER BY local_date, observed_at_utc, revision, id''',
            tuple(params),
        ).fetchall()
        conn.close()
        return [self._deserialize_readiness_snapshot(row) for row in rows]

    def get_latest_readiness_snapshot(
        self, *, capture_mode=None, local_date_max=None
    ):
        """Chronologically latest snapshot row at or before `local_date_max`.

        `revision` монотонна только внутри одного `target_key`, а target key
        содержит local_date (`readiness:<mode>:YYYY-MM-DD`, issue #731) —
        для нового дня счёт начинается заново. Поэтому хронологический выбор —
        сначала самая поздняя `local_date`, затем максимальная `revision`
        внутри неё, `id` как tie-break. Глобальная сортировка по `revision`
        выбирала бы вчерашнюю revision=3 вместо сегодняшней revision=1
        (находка дельта-ревью #733 от 7abe865). Returns a deserialized row
        or None when nothing qualifies.
        """
        clauses, params = [], []
        if capture_mode is not None:
            clauses.append('capture_mode = ?')
            params.append(str(capture_mode))
        if local_date_max is not None:
            clauses.append('local_date <= ?')
            params.append(str(local_date_max))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f'''SELECT * FROM readiness_snapshots {where}
                ORDER BY local_date DESC, revision DESC, id DESC LIMIT 1''',
            tuple(params),
        ).fetchone()
        conn.close()
        return self._deserialize_readiness_snapshot(row)

    def _deserialize_readiness_snapshot(self, row):
        if row is None:
            return None
        value = dict(row)
        mapping = {
            'eligibility_reasons_json': ('eligibility_reasons', []),
            'factors_json': ('factors', []), 'drivers_json': ('drivers', []),
            'missing_inputs_json': ('missing_inputs', []), 'tsb_json': ('tsb', {}),
            'provenance_json': ('provenance', {}), 'snapshot_json': ('snapshot', {}),
        }
        for source, (target, fallback) in mapping.items():
            value[target] = self._json_load(value.pop(source, None), fallback)
        value['is_provisional'] = bool(value.get('is_provisional'))
        value['stale'] = bool(value.get('stale'))
        return value

    def save_recovery_episode(self, payload):
        """Atomically append one immutable recovery-episode revision."""
        required = {
            'fingerprint', 'target_key', 'session_id', 'session_date',
            'capture_mode', 'status', 'rule_version',
        }
        missing = sorted(required - set(payload or {}))
        if missing:
            raise ValueError(f"missing recovery episode fields: {missing}")
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute(
                'SELECT * FROM recovery_episodes WHERE fingerprint = ?',
                (str(payload['fingerprint']),),
            ).fetchone()
            if existing is not None:
                conn.commit()
                return {'episode': self._deserialize_recovery_episode(existing), 'created': False}
            previous = conn.execute(
                '''SELECT id, revision FROM recovery_episodes
                   WHERE target_key = ? ORDER BY revision DESC, id DESC LIMIT 1''',
                (str(payload['target_key']),),
            ).fetchone()
            revision = int(previous['revision']) + 1 if previous else 1
            scalar_columns = (
                'fingerprint', 'target_key', 'revision', 'supersedes_episode_id',
                'session_id', 'plan_checkpoint_id', 'match_revision_id', 'feedback_id',
                'session_date', 'iso_week', 'capture_mode', 'status', 'rule_version',
                'template_id', 'stimulus_family', 'sport', 'role', 'phase', 'actual_tss',
                'load_bucket', 'adherence', 'rpe_band', 'pre_snapshot_id',
                'd1_snapshot_id', 'd2_snapshot_id', 'd3_snapshot_id',
            )
            scalar_values = (
                str(payload['fingerprint']), str(payload['target_key']), revision,
                int(previous['id']) if previous else None, str(payload['session_id']),
                payload.get('plan_checkpoint_id'), payload.get('match_revision_id'),
                payload.get('feedback_id'), str(payload['session_date']),
                payload.get('iso_week'), str(payload['capture_mode']), str(payload['status']),
                str(payload['rule_version']), payload.get('template_id'),
                payload.get('stimulus_family'), payload.get('sport'), payload.get('role'),
                payload.get('phase'), payload.get('actual_tss'), payload.get('load_bucket'),
                payload.get('adherence'), payload.get('rpe_band'), payload.get('pre_snapshot_id'),
                payload.get('d1_snapshot_id'), payload.get('d2_snapshot_id'),
                payload.get('d3_snapshot_id'),
            )
            json_columns = (
                'exclusion_reasons_json', 'planned_json', 'actual_json', 'feedback_json',
                'outcome_json', 'confounders_json',
            )
            json_values = tuple(
                self._json_value(payload.get(key) or ([] if key == 'exclusion_reasons' else {}))
                for key in ('exclusion_reasons', 'planned', 'actual', 'feedback', 'outcome', 'confounders')
            )
            columns = scalar_columns + json_columns
            values = scalar_values + json_values
            cursor = conn.execute(
                f"INSERT INTO recovery_episodes ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
            row = conn.execute(
                'SELECT * FROM recovery_episodes WHERE id = ?', (int(cursor.lastrowid),)
            ).fetchone()
            conn.commit()
            return {'episode': self._deserialize_recovery_episode(row), 'created': True}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_recovery_episodes(self, *, latest_only=False, capture_mode=None):
        params = []
        where = ''
        if capture_mode is not None:
            where = 'WHERE capture_mode = ?'
            params.append(str(capture_mode))
        if latest_only:
            query = f'''
                SELECT episode.* FROM recovery_episodes episode
                JOIN (
                    SELECT target_key, MAX(revision) AS revision
                    FROM recovery_episodes {where} GROUP BY target_key
                ) latest ON latest.target_key = episode.target_key
                        AND latest.revision = episode.revision
                {'WHERE episode.capture_mode = ?' if capture_mode is not None else ''}
                ORDER BY episode.session_date, episode.target_key
            '''
            query_params = tuple(params + (params if capture_mode is not None else []))
        else:
            query = f'''SELECT * FROM recovery_episodes {where}
                        ORDER BY session_date, target_key, revision'''
            query_params = tuple(params)
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        rows = conn.execute(query, query_params).fetchall()
        conn.close()
        return [self._deserialize_recovery_episode(row) for row in rows]

    def _deserialize_recovery_episode(self, row):
        if row is None:
            return None
        value = dict(row)
        for source, target, fallback in (
            ('exclusion_reasons_json', 'exclusion_reasons', []),
            ('planned_json', 'planned', {}), ('actual_json', 'actual', {}),
            ('feedback_json', 'feedback', {}), ('outcome_json', 'outcome', {}),
            ('confounders_json', 'confounders', {}),
        ):
            value[target] = self._json_load(value.pop(source, None), fallback)
        return value

    def planning_write_context(self, *, allow_inactive: bool = False) -> dict[str, Any]:
        """Capture selected cycle and head once before calculating a mutation."""
        from data.planning_cycle_writes import read_write_context
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            context = read_write_context(conn, allow_inactive=allow_inactive)
            context["_checkpoint"] = self._get_current_planning_checkpoint(conn)
            return context
        finally:
            conn.rollback()
            conn.close()

    @backup_write
    def save_planning_checkpoint(self, checkpoint_data, *, cycle_context=None, cycle_action="adjustment",
                                 restore_legacy=False, settings_write=None):
        """Сохраняет компактный planning checkpoint для dashboard/AI handoff."""
        if not checkpoint_data or not isinstance(checkpoint_data, dict):
            raise ValueError("checkpoint_data must be a non-empty dict")

        if cycle_context is None:
            from models.planning_build_confirmation import PlanningBuildPreviewError
            raise PlanningBuildPreviewError("cycle_context_required", "Сохранение требует контекста цикла. Откройте план в web-интерфейсе и подтвердите изменения.")

        from models.planning_build_confirmation import canonical_json
        payload = canonical_json(checkpoint_data)

        conn = self._connect()
        try:
            from data.planning_cycle_writes import guard_write, append_cycle_child
            conn.execute("BEGIN IMMEDIATE")
            current = guard_write(conn, cycle_context)
            saved = self._insert_planning_checkpoint(conn, checkpoint_data, payload=payload)
            append_cycle_child(conn, current, checkpoint_data, saved["id"], action=cycle_action, restore_legacy=restore_legacy)
            for key, value in (settings_write or {}).items():
                conn.execute("INSERT INTO user_settings(key,value,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=CURRENT_TIMESTAMP", (key, value))
            conn.commit()
            return saved
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _insert_planning_checkpoint(self, conn, checkpoint_data, *, payload=None):
        """Insert on the caller's transaction; never commit or open a connection."""
        if payload is None:
            payload = json.dumps(checkpoint_data, ensure_ascii=False)
        cursor = conn.execute(
            "INSERT INTO planning_checkpoints (goal_type, distance, weeks_to_race, checkpoint_data) "
            "VALUES (?, ?, ?, ?)",
            (self.clean_value(checkpoint_data.get('goal_type')),
             self.clean_value(checkpoint_data.get('distance')),
             self.clean_value(checkpoint_data.get('weeks_to_race')), payload),
        )
        row = conn.execute(
            "SELECT id, goal_type, distance, weeks_to_race, checkpoint_data, created_at "
            "FROM planning_checkpoints WHERE id = ?", (cursor.lastrowid,),
        ).fetchone()
        return self._deserialize_planning_checkpoint_row(row)

    @backup_write
    def commit_coach_plan_mutation(
        self,
        *,
        action,
        base_checkpoint_id,
        checkpoint_data=None,
        constraint_payload=None,
        constraint_id=None,
        cycle_context=None,
    ):
        """Commit one confirmed coach mutation without a partial-write window.

        The active checkpoint is checked after ``BEGIN IMMEDIATE`` has acquired
        the writer lock.  Constraint create/retract and the optional child
        checkpoint therefore either commit together or roll back together.
        Planning code prepares the immutable checkpoint payload before entering
        this short transaction; provider delivery is deliberately outside it.
        """
        allowed_actions = {
            "create_plan_constraint",
            "retract_plan_constraint",
            "repair_plan_day",
        }
        action = str(action or "").strip()
        if action not in allowed_actions:
            raise ValueError(f"action must be one of {sorted(allowed_actions)}")
        expected_base = int(base_checkpoint_id or 0)
        if checkpoint_data is not None and not isinstance(checkpoint_data, dict):
            raise ValueError("checkpoint_data must be a dict or None")

        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            from data.planning_cycle_writes import guard_write, append_cycle_child
            ledger_only = checkpoint_data is None and action != "repair_plan_day"
            current = guard_write(conn, cycle_context, allow_inactive=ledger_only)
            if int(current["checkpoint_id"] or 0) != expected_base:
                from models.planning_build_confirmation import PlanningBuildPreviewError
                raise PlanningBuildPreviewError("cycle_stale", "Версия плана изменилась.")

            constraint_row = None
            if action == "create_plan_constraint":
                payload = dict(constraint_payload or {})
                allowed_kinds = {
                    "sick",
                    "unavailable",
                    "forced_rest",
                    "manual_delete",
                    "disabled_plan_day",
                }
                scope = payload.get("cycle_scope")
                if scope not in {"athlete", "cycle"} or (scope == "cycle" and payload.get("cycle_id") != current["cycle_id"]):
                    from models.planning_build_confirmation import PlanningBuildPreviewError
                    raise PlanningBuildPreviewError("constraint_scope_required", "Укажите принадлежность ограничения.")
                if scope == "cycle":
                    from data.planning_cycle_writes import require_actionable
                    require_actionable(current)
                kind = str(payload.get("kind") or "").strip()
                if kind not in allowed_kinds:
                    raise ValueError(f"kind must be one of {sorted(allowed_kinds)}")
                date_value = str(payload.get("date") or "").strip()[:10]
                if not date_value:
                    raise ValueError("date must be non-empty")
                from models.coach_constraints import normalize_constraint_sport

                sport = normalize_constraint_sport(payload.get("sport"))
                metadata = payload.get("metadata") or {}
                if not isinstance(metadata, dict):
                    raise ValueError("metadata must be a dict")
                cursor = conn.execute(
                    '''
                    INSERT INTO coach_constraints
                        (date, kind, status, source, note, plan_id, session_id,
                         metadata_json, sport, cycle_scope, cycle_id)
                    VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        self.clean_value(date_value),
                        self.clean_value(kind),
                        self.clean_value(str(payload.get("source") or "coach").strip() or "coach"),
                        self.clean_value(payload.get("note")),
                        self.clean_value(payload.get("plan_id")),
                        self.clean_value(payload.get("session_id")),
                        json.dumps(metadata, ensure_ascii=False, default=str),
                        self.clean_value(sport),
                        payload["cycle_scope"], payload.get("cycle_id"),
                    ),
                )
                created_id = int(cursor.lastrowid)
                constraint_row = conn.execute(
                    '''
                    SELECT id, date, kind, status, source, note, plan_id, session_id,
                           metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
                    FROM coach_constraints WHERE id = ?
                    ''',
                    (created_id,),
                ).fetchone()
                if checkpoint_data is not None:
                    checkpoint_data = self._replace_json_value(
                        checkpoint_data,
                        "__coach_constraint_id__",
                        created_id,
                    )

            elif action == "retract_plan_constraint":
                if constraint_id is None:
                    raise ValueError("constraint_id is required")
                existing = conn.execute(
                    '''
                    SELECT id, date, kind, status, source, note, plan_id, session_id,
                           metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
                    FROM coach_constraints WHERE id = ? AND status = 'active'
                    ''',
                    (int(constraint_id),),
                ).fetchone()
                if existing is None:
                    raise ValueError("active constraint not found")
                if existing["cycle_scope"] != "athlete" and (existing["cycle_scope"] != "cycle" or existing["cycle_id"] != current["cycle_id"]):
                    from models.planning_build_confirmation import PlanningBuildPreviewError
                    raise PlanningBuildPreviewError("cycle_not_current", "Ограничение относится к другому или неизвестному циклу.")
                resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
                conn.execute(
                    "UPDATE coach_constraints SET status = 'inactive', resolved_at = ? "
                    "WHERE id = ? AND status = 'active'",
                    (resolved_at, int(constraint_id)),
                )
                constraint_row = conn.execute(
                    '''
                    SELECT id, date, kind, status, source, note, plan_id, session_id,
                           metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
                    FROM coach_constraints WHERE id = ?
                    ''',
                    (int(constraint_id),),
                ).fetchone()

            saved_checkpoint = None
            if checkpoint_data is not None:
                saved = self._insert_planning_checkpoint(conn, checkpoint_data)
                append_cycle_child(conn, current, checkpoint_data, saved["id"])
                saved_checkpoint = conn.execute(
                    "SELECT id,goal_type,distance,weeks_to_race,checkpoint_data,created_at FROM planning_checkpoints WHERE id=?",
                    (saved["id"],)).fetchone()

            conn.commit()
            return {
                "constraint": self._deserialize_coach_constraint_row(constraint_row),
                "checkpoint": self._deserialize_planning_checkpoint_row(saved_checkpoint),
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @classmethod
    def _replace_json_value(cls, value, old, new):
        """Return a JSON-shaped copy with one sentinel value replaced."""
        if isinstance(value, dict):
            return {key: cls._replace_json_value(item, old, new) for key, item in value.items()}
        if isinstance(value, list):
            return [cls._replace_json_value(item, old, new) for item in value]
        return new if value == old else value

    def get_current_planning_checkpoint(self) -> dict[str, Any] | None:
        """Read the explicit selection; never fall back to raw latest history."""
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            return self._get_current_planning_checkpoint(conn)
        finally:
            conn.rollback()
            conn.close()

    def _get_current_planning_checkpoint(self, conn: sqlite3.Connection) -> dict[str, Any] | None:
        """Read on the caller's coherent transaction, without side effects."""
        from models.planning_cycle import cycle_checkpoint_reason

        if not conn.in_transaction:
            raise RuntimeError("Current checkpoint read requires a transaction")
        store = PlanningCycleStore(conn)
        selected_id = store.state()["current_cycle_id"]
        if selected_id is None:
            return None
        cycle = store.cycle(selected_id)
        if not cycle or cycle["status"] != "open":
            return None
        checkpoint_id = cycle["current_checkpoint_id"]
        checkpoint = store.checkpoint(checkpoint_id)
        reason = cycle_checkpoint_reason(cycle, checkpoint,
                                         mapping_valid=store.version_cycle(checkpoint_id) == selected_id)
        if reason:
            # A readable snapshot with unknown actual dates remains inspectable;
            # cycle_context (not this accessor) controls whether editing is safe.
            snapshot = (checkpoint or {}).get("goal_plan_snapshot")
            readable_gap = (reason.startswith("checkpoint_")
                            and reason not in {"checkpoint_missing", "checkpoint_cycle_mismatch"}
                            and isinstance(snapshot, dict) and bool(snapshot)
                            and cycle["start_date"] is None and cycle["end_date"] is None)
            if not readable_gap:
                return None
        row = conn.execute("SELECT id,goal_type,distance,weeks_to_race,checkpoint_data,created_at "
                           "FROM planning_checkpoints WHERE id=?", (checkpoint_id,)).fetchone()
        return self._deserialize_planning_checkpoint_row(row)

    def get_latest_planning_checkpoint(self):
        """Возвращает последний planning checkpoint или None."""
        conn = self._connect()
        try:
            return self._get_latest_planning_checkpoint(conn)
        finally:
            conn.close()

    def _get_latest_planning_checkpoint(self, conn):
        """Read on the caller's transaction without opening or closing it."""
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, goal_type, distance, weeks_to_race, checkpoint_data, created_at
            FROM planning_checkpoints
            ORDER BY id DESC
            LIMIT 1
            '''
        )
        row = cursor.fetchone()
        return self._deserialize_planning_checkpoint_row(row)

    def get_planning_checkpoint(self, checkpoint_id):
        """Возвращает planning checkpoint по id или None."""
        if checkpoint_id is None:
            return None

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, goal_type, distance, weeks_to_race, checkpoint_data, created_at
            FROM planning_checkpoints
            WHERE id = ?
            LIMIT 1
            ''',
            (int(checkpoint_id),),
        )
        row = cursor.fetchone()
        conn.close()
        return self._deserialize_planning_checkpoint_row(row)

    def get_recent_planning_checkpoints(self, limit=3):
        """Возвращает последние planning checkpoints для dashboard/AI surfaces."""
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, goal_type, distance, weeks_to_race, checkpoint_data, created_at
            FROM planning_checkpoints
            ORDER BY id DESC
            LIMIT ?
            ''',
            (max(1, int(limit or 1)),),
        )
        rows = cursor.fetchall()
        conn.close()
        return [item for item in (self._deserialize_planning_checkpoint_row(row) for row in rows) if item]

    def get_planning_checkpoints_for_session(self, session_id):
        """Return checkpoints containing one immutable planned session id."""
        target = str(session_id or "").strip()
        if not target:
            return []
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT pc.id, pc.goal_type, pc.distance, pc.weeks_to_race,
                   pc.checkpoint_data, pc.created_at
            FROM planning_checkpoints AS pc
            WHERE json_valid(pc.checkpoint_data)
              AND EXISTS (
                SELECT 1
                FROM json_tree(pc.checkpoint_data) AS node
                WHERE node.key = 'session_id'
                  AND CAST(node.value AS TEXT) = ?
            )
            ORDER BY pc.id DESC
            ''',
            (target,),
        )
        rows = cursor.fetchall()
        conn.close()
        return [
            item
            for item in (
                self._deserialize_planning_checkpoint_row(row) for row in rows
            )
            if item
        ]

    def get_planning_checkpoints_for_sessions(self, session_ids):
        """Return newest-first checkpoints for many planned session ids at once."""
        targets = sorted(
            {
                str(session_id).strip()
                for session_id in session_ids or []
                if str(session_id or '').strip()
            }
        )
        result = {session_id: [] for session_id in targets}
        if not targets:
            return result
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT DISTINCT CAST(node.value AS TEXT) AS matched_session_id,
                   pc.id, pc.goal_type, pc.distance, pc.weeks_to_race,
                   pc.checkpoint_data, pc.created_at
            FROM planning_checkpoints AS pc
            JOIN json_tree(
                CASE
                    WHEN json_valid(pc.checkpoint_data) THEN pc.checkpoint_data
                    ELSE '{}'
                END
            ) AS node ON node.key = 'session_id'
            WHERE CAST(node.value AS TEXT) IN (
                SELECT CAST(value AS TEXT) FROM json_each(?)
            )
            ORDER BY pc.id DESC
            ''',
            (json.dumps(targets),),
        )
        rows = cursor.fetchall()
        conn.close()
        checkpoint_cache = {}
        for row in rows:
            session_id = str(row[0])
            checkpoint_id = int(row[1])
            if checkpoint_id not in checkpoint_cache:
                checkpoint_cache[checkpoint_id] = (
                    self._deserialize_planning_checkpoint_row(row[1:])
                )
            checkpoint = checkpoint_cache[checkpoint_id]
            if checkpoint is not None and session_id in result:
                result[session_id].append(checkpoint)
        return result

    def get_latest_planning_checkpoints_for_dates(
        self,
        session_dates,
        *,
        not_after_by_date=None,
    ):
        """Return the newest qualifying checkpoint for each requested session date."""
        targets = sorted(
            {
                str(value).strip()
                for value in session_dates or []
                if _CURSOR_DATE_RE.fullmatch(str(value or "").strip())
            }
        )
        if not targets:
            return {}
        bounded = not_after_by_date is not None
        cutoffs = {}
        if bounded:
            raw_cutoffs = (
                not_after_by_date if isinstance(not_after_by_date, Mapping) else {}
            )
            for session_date in targets:
                raw_cutoff = str(raw_cutoffs.get(session_date) or "").strip()
                if not raw_cutoff:
                    continue
                try:
                    datetime.fromisoformat(raw_cutoff.replace("Z", "+00:00"))
                except ValueError:
                    continue
                cutoffs[session_date] = raw_cutoff
            targets = sorted(cutoffs)
            if not targets:
                return {}
        conn = self._connect()
        cursor = conn.cursor()
        if bounded:
            cursor.execute(
                '''
                SELECT DISTINCT CAST(node.value AS TEXT) AS session_date,
                       pc.id, pc.goal_type, pc.distance, pc.weeks_to_race,
                       pc.checkpoint_data, pc.created_at
                FROM planning_checkpoints AS pc
                JOIN json_tree(
                    CASE
                        WHEN json_valid(pc.checkpoint_data) THEN pc.checkpoint_data
                        ELSE '{}'
                    END
                ) AS node ON node.key = 'date'
                JOIN json_each(?) AS requested
                  ON CAST(node.value AS TEXT) = CAST(requested.key AS TEXT)
                WHERE node.fullkey LIKE '%session_templates%'
                  AND datetime(pc.created_at) <= datetime(
                      CAST(requested.value AS TEXT)
                  )
                ORDER BY datetime(pc.created_at) DESC, pc.id DESC
                ''',
                (json.dumps(cutoffs),),
            )
        else:
            cursor.execute(
                '''
                SELECT DISTINCT CAST(node.value AS TEXT) AS session_date,
                       pc.id, pc.goal_type, pc.distance, pc.weeks_to_race,
                       pc.checkpoint_data, pc.created_at
                FROM planning_checkpoints AS pc
                JOIN json_tree(
                    CASE
                        WHEN json_valid(pc.checkpoint_data) THEN pc.checkpoint_data
                        ELSE '{}'
                    END
                ) AS node ON node.key = 'date'
                WHERE CAST(node.value AS TEXT) IN (
                    SELECT CAST(value AS TEXT) FROM json_each(?)
                )
                  AND node.fullkey LIKE '%session_templates%'
                ORDER BY pc.id DESC
                ''',
                (json.dumps(targets),),
            )
        rows = cursor.fetchall()
        conn.close()
        result = {}
        checkpoint_cache = {}
        for row in rows:
            session_date = str(row[0])
            if session_date in result:
                continue
            checkpoint_id = int(row[1])
            if checkpoint_id not in checkpoint_cache:
                checkpoint_cache[checkpoint_id] = (
                    self._deserialize_planning_checkpoint_row(row[1:])
                )
            checkpoint = checkpoint_cache[checkpoint_id]
            if checkpoint is not None:
                result[session_date] = checkpoint
        return result

    def _deserialize_planning_checkpoint_row(self, row):
        if not row:
            return None

        checkpoint_payload = {}
        raw_payload = row[4]
        if raw_payload:
            try:
                checkpoint_payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                checkpoint_payload = {}

        result = dict(checkpoint_payload) if isinstance(checkpoint_payload, dict) else {}
        result.update(
            {
                'id': row[0],
                'goal_type': row[1] or result.get('goal_type'),
                'distance': row[2] or result.get('distance'),
                'weeks_to_race': row[3] if row[3] is not None else result.get('weeks_to_race'),
                'created_at': row[5],
            }
        )
        return result

    @backup_write
    def save_coach_decision(
        self,
        decision_type,
        reason,
        workout_id=None,
        chat_id=None,
        message_id=None,
        metrics_window_days=None,
        as_of_date=None,
        decision_event_id=None,
        narrative_gate=None,
        date=None,
        trigger=None,
        trigger_source=None,
        scope=None,
        outcome=None,
        revisit_at=None,
        revisit_reason=None,
        *,
        transaction: sqlite3.Connection | None = None,
    ):
        """Сохраняет решение коуча для audit trail (Agent Log v2, issue #501).

        Новые поля ``trigger``/``trigger_source``/``scope``/``outcome``/
        ``revisit_at``/``revisit_reason`` опциональны и хранятся как TEXT;
        ``None`` означает «не зафиксировано» (legacy-строка). Метод
        идемпотентен по ``decision_event_id``: повторная запись события
        (replay/retry) возвращает уже существующую строку, не создавая
        дубль логического решения. При передаче transaction вызывающий
        код владеет BEGIN IMMEDIATE, commit/rollback и границей бэкапа.
        """
        from models.coach_decisions import (
            DECISION_OUTCOMES,
            DECISION_SCOPES,
            DECISION_TRIGGERS,
        )

        allowed = {"Push", "Moderate", "Recovery", "Monitor"}
        decision_type = str(decision_type or "").strip()
        if decision_type not in allowed:
            raise ValueError(f"decision_type must be one of {sorted(allowed)}")

        reason = " ".join(str(reason or "").split())
        if not reason:
            raise ValueError("reason must be non-empty")

        for name, value, allowed_values in (
            ("trigger", trigger, DECISION_TRIGGERS),
            ("scope", scope, DECISION_SCOPES),
            ("outcome", outcome, DECISION_OUTCOMES),
        ):
            if value is not None and str(value).strip() not in allowed_values:
                raise ValueError(
                    f"{name} must be one of {sorted(allowed_values)} (got {value!r})"
                )

        if date is None:
            date = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        elif isinstance(date, datetime):
            date = date.replace(microsecond=0).isoformat()
        else:
            date = str(date)

        gate = dict(narrative_gate or {})
        gate_reason_codes = [str(code) for code in gate.get("reason_codes") or []]

        decision_event_id = self.clean_value(decision_event_id)
        if transaction is not None and not transaction.in_transaction:
            raise ValueError("An active write transaction is required")
        conn = self._connect() if transaction is None else transaction
        cursor = conn.cursor()
        if decision_event_id:
            # Claim the single SQLite writer before checking the event key.
            # Without one transaction, concurrent retries can all observe
            # "missing" and then insert duplicate logical decisions (#501).
            # BEGIN IMMEDIATE preserves legacy duplicate rows while making all
            # new writes through this boundary atomic.
            if transaction is None:
                cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                '''
                SELECT id
                FROM coach_decisions
                WHERE decision_event_id = ?
                ORDER BY id
                LIMIT 1
                ''',
                (decision_event_id,),
            )
            existing = cursor.fetchone()
            if existing is not None:
                cursor.execute(
                    '''
                    SELECT id, date, decision_type, reason, workout_id, chat_id, message_id,
                           metrics_window_days, as_of_date, created_at, decision_event_id,
                           narrative_gate_outcome, narrative_gate_reason_codes_json,
                           narrative_gate_rule_version, narrative_evidence_version,
                           narrative_evidence_fingerprint,
                           trigger, trigger_source, scope, outcome, revisit_at, revisit_reason
                    FROM coach_decisions
                    WHERE id = ?
                    ''',
                    (existing[0],),
                )
                row = cursor.fetchone()
                if transaction is None:
                    conn.commit()
                    conn.close()
                return self._deserialize_coach_decision_row(row)
        cursor.execute(
            '''
            INSERT INTO coach_decisions
                (date, decision_type, reason, workout_id, chat_id, message_id,
                 metrics_window_days, as_of_date, decision_event_id,
                 narrative_gate_outcome, narrative_gate_reason_codes_json,
                 narrative_gate_rule_version, narrative_evidence_version,
                 narrative_evidence_fingerprint,
                 trigger, trigger_source, scope, outcome, revisit_at, revisit_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.clean_value(date),
                self.clean_value(decision_type),
                self.clean_value(reason),
                self.clean_value(workout_id),
                self.clean_value(chat_id),
                self.clean_value(message_id),
                self.clean_value(metrics_window_days),
                self.clean_value(as_of_date),
                decision_event_id,
                self.clean_value(gate.get("outcome")),
                json.dumps(gate_reason_codes, ensure_ascii=False),
                self.clean_value(gate.get("rule_version")),
                self.clean_value(gate.get("evidence_version")),
                self.clean_value(gate.get("evidence_fingerprint")),
                self.clean_value(trigger),
                self.clean_value(trigger_source),
                self.clean_value(scope),
                self.clean_value(outcome),
                self.clean_value(revisit_at),
                self.clean_value(revisit_reason),
            ),
        )
        decision_id = cursor.lastrowid
        cursor.execute(
            '''
            SELECT id, date, decision_type, reason, workout_id, chat_id, message_id,
                   metrics_window_days, as_of_date, created_at, decision_event_id,
                   narrative_gate_outcome, narrative_gate_reason_codes_json,
                   narrative_gate_rule_version, narrative_evidence_version,
                   narrative_evidence_fingerprint,
                   trigger, trigger_source, scope, outcome, revisit_at, revisit_reason
            FROM coach_decisions
            WHERE id = ?
            ''',
            (decision_id,),
        )
        row = cursor.fetchone()
        if transaction is None:
            conn.commit()
            conn.close()
        return self._deserialize_coach_decision_row(row)

    def get_coach_decisions(self, days=30, limit=100):
        """Возвращает решения коуча за последние N дней, новые первыми."""
        cutoff_date = self._cutoff_date(days)
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, date, decision_type, reason, workout_id, chat_id, message_id,
                   metrics_window_days, as_of_date, created_at, decision_event_id,
                   narrative_gate_outcome, narrative_gate_reason_codes_json,
                   narrative_gate_rule_version, narrative_evidence_version,
                   narrative_evidence_fingerprint,
                   trigger, trigger_source, scope, outcome, revisit_at, revisit_reason
            FROM coach_decisions
            WHERE substr(date, 1, 10) >= ?
            ORDER BY date DESC, id DESC
            LIMIT ?
            ''',
            (cutoff_date, max(1, int(limit or 1))),
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._deserialize_coach_decision_row(row) for row in rows]

    def _deserialize_coach_decision_row(self, row):
        if not row:
            return None
        try:
            gate_reason_codes = json.loads(row[12]) if len(row) > 12 and row[12] else []
        except (TypeError, json.JSONDecodeError):
            gate_reason_codes = []
        return {
            'id': row[0],
            'date': row[1],
            'decision_type': row[2],
            'reason': row[3],
            'workout_id': row[4],
            'chat_id': row[5],
            'message_id': row[6],
            'metrics_window_days': row[7] if len(row) > 8 else None,
            'as_of_date': row[8] if len(row) > 8 else None,
            'created_at': row[9] if len(row) > 9 else row[7],
            'decision_event_id': row[10] if len(row) > 10 else None,
            'narrative_gate_outcome': row[11] if len(row) > 11 else None,
            'narrative_gate_reason_codes': gate_reason_codes,
            'narrative_gate_rule_version': row[13] if len(row) > 13 else None,
            'narrative_evidence_version': row[14] if len(row) > 14 else None,
            'narrative_evidence_fingerprint': row[15] if len(row) > 15 else None,
            # Agent Log v2 (issue #501). Len-guards keep short/legacy rows safe.
            'trigger': row[16] if len(row) > 16 else None,
            'trigger_source': row[17] if len(row) > 17 else None,
            'scope': row[18] if len(row) > 18 else None,
            'outcome': row[19] if len(row) > 19 else None,
            'revisit_at': row[20] if len(row) > 20 else None,
            'revisit_reason': row[21] if len(row) > 21 else None,
        }

    @backup_write
    def save_recovery_decision(
        self,
        fingerprint,
        outcome,
        reason,
        report,
        plan_checkpoint_id=None,
        date=None,
    ):
        """Идемпотентно сохраняет один исход salience-gate."""
        allowed_outcomes = {"silence", "data_gap", "conflict"}
        fingerprint = str(fingerprint or "").strip()
        outcome = str(outcome or "").strip()
        reason = " ".join(str(reason or "").split())
        if not fingerprint:
            raise ValueError("fingerprint must be non-empty")
        if outcome not in allowed_outcomes:
            raise ValueError(f"outcome must be one of {sorted(allowed_outcomes)}")
        if not reason:
            raise ValueError("reason must be non-empty")
        if not isinstance(report, dict):
            raise ValueError("report must be a dict")

        if date is None:
            date = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        elif isinstance(date, datetime):
            date = date.replace(microsecond=0).isoformat()
        else:
            date = str(date)

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            '''
            INSERT OR IGNORE INTO recovery_decisions
                (fingerprint, date, outcome, reason, report_json, plan_checkpoint_id)
            VALUES (?, ?, ?, ?, ?, ?)
            ''',
            (
                self.clean_value(fingerprint),
                self.clean_value(date),
                self.clean_value(outcome),
                self.clean_value(reason),
                json.dumps(report, ensure_ascii=False, default=str),
                self.clean_value(plan_checkpoint_id),
            ),
        )
        created = cursor.rowcount == 1
        cursor.execute(
            '''
            SELECT id, fingerprint, date, outcome, reason, report_json,
                   plan_checkpoint_id, proposal_id, created_at
            FROM recovery_decisions
            WHERE fingerprint = ?
            LIMIT 1
            ''',
            (fingerprint,),
        )
        row = cursor.fetchone()
        decision = self._deserialize_recovery_decision_row(row)
        checkpoint_id = self._optional_int(plan_checkpoint_id)
        evidence_revision = None
        evidence_token = None
        if checkpoint_id is not None and outcome != "data_gap":
            cursor.execute(
                '''
                SELECT revision, fingerprint, outcome
                FROM recovery_evidence_heads
                WHERE plan_checkpoint_id = ?
                ''',
                (checkpoint_id,),
            )
            head = cursor.fetchone()
            changed = not (
                head
                and str(head[1]) == fingerprint
                and str(head[2]) == outcome
            )
            evidence_revision = int(head[0]) + 1 if head and changed else (
                int(head[0]) if head else 1
            )
            updated_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
            if head is None:
                cursor.execute(
                    '''
                    INSERT INTO recovery_evidence_heads
                        (plan_checkpoint_id, revision, fingerprint, outcome,
                         decision_id, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        checkpoint_id,
                        evidence_revision,
                        fingerprint,
                        outcome,
                        int(decision["id"]),
                        updated_at,
                    ),
                )
            elif changed:
                cursor.execute(
                    '''
                    UPDATE recovery_evidence_heads
                    SET revision = ?, fingerprint = ?, outcome = ?,
                        decision_id = ?, updated_at = ?
                    WHERE plan_checkpoint_id = ?
                    ''',
                    (
                        evidence_revision,
                        fingerprint,
                        outcome,
                        int(decision["id"]),
                        updated_at,
                        checkpoint_id,
                    ),
                )
            evidence_token = f"{checkpoint_id}:{evidence_revision}:{fingerprint}"
            if outcome == "silence":
                result_json = json.dumps(
                    {
                        "reason": "superseded_by_newer_recovery_evidence",
                        "evidence_fingerprint": fingerprint,
                        "evidence_revision": evidence_revision,
                    },
                    ensure_ascii=False,
                )
                cursor.execute(
                    '''
                    UPDATE coach_proposals
                    SET status = 'superseded', result_json = ?, error = NULL,
                        resolved_at = ?
                    WHERE action = 'recovery_replan'
                      AND status = 'pending'
                      AND base_checkpoint_id = ?
                    ''',
                    (result_json, updated_at, checkpoint_id),
                )
        conn.commit()
        conn.close()
        return {
            "decision": decision,
            "created": created,
            "evidence_revision": evidence_revision,
            "evidence_token": evidence_token,
        }

    def link_recovery_decision_proposal(self, decision_id, proposal_id):
        """Связывает recovery decision с durable proposal."""
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE recovery_decisions
            SET proposal_id = ?
            WHERE id = ?
            ''',
            (int(proposal_id), int(decision_id)),
        )
        cursor.execute(
            '''
            SELECT id, fingerprint, date, outcome, reason, report_json,
                   plan_checkpoint_id, proposal_id, created_at
            FROM recovery_decisions
            WHERE id = ?
            ''',
            (int(decision_id),),
        )
        row = cursor.fetchone()
        conn.commit()
        conn.close()
        return self._deserialize_recovery_decision_row(row)

    def get_recovery_evidence_head(self, checkpoint_id: int) -> dict[str, Any] | None:
        """Current durable decision identity and linked proposal; read only."""
        conn = self._connect()
        try:
            row = conn.execute(
                """SELECT h.revision, h.fingerprint, h.outcome, h.decision_id,
                          d.proposal_id
                   FROM recovery_evidence_heads h
                   JOIN recovery_decisions d ON d.id = h.decision_id
                   WHERE h.plan_checkpoint_id = ?""",
                (int(checkpoint_id),),
            ).fetchone()
            if row is None:
                return None
            return dict(zip(("revision", "fingerprint", "outcome", "decision_id", "proposal_id"), row))
        finally:
            conn.close()

    def get_recovery_decisions(self, days=30, limit=100):
        """Возвращает recovery decisions за последние N дней, новые первыми."""
        cutoff_date = self._cutoff_date(days)
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, fingerprint, date, outcome, reason, report_json,
                   plan_checkpoint_id, proposal_id, created_at
            FROM recovery_decisions
            WHERE substr(date, 1, 10) >= ?
            ORDER BY date DESC, id DESC
            LIMIT ?
            ''',
            (cutoff_date, max(1, int(limit or 1))),
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._deserialize_recovery_decision_row(row) for row in rows]

    @staticmethod
    def _deserialize_recovery_decision_row(row):
        if not row:
            return None
        try:
            report = json.loads(row[5]) if row[5] else {}
        except (TypeError, json.JSONDecodeError):
            report = {}
        return {
            'id': row[0],
            'fingerprint': row[1],
            'date': row[2],
            'outcome': row[3],
            'reason': row[4],
            'report': report if isinstance(report, dict) else {},
            'plan_checkpoint_id': row[6],
            'proposal_id': row[7],
            'created_at': row[8],
        }

    def save_session_quality_prediction(
        self,
        *,
        fingerprint,
        target_key,
        rule_version,
        target_date,
        plan_checkpoint_id,
        plan_session_index,
        planned_session,
        forecast,
        inputs,
        evidence,
        recovery_decision_id=None,
        created_at=None,
    ):
        """Append one immutable forecast revision, idempotent by fingerprint."""
        if not isinstance(planned_session, dict) or not isinstance(forecast, dict):
            raise ValueError("planned_session and forecast must be dicts")
        if not isinstance(inputs, dict) or not isinstance(evidence, list):
            raise ValueError("inputs must be a dict and evidence must be a list")
        fingerprint = str(fingerprint or "").strip()
        target_key = str(target_key or "").strip()
        rule_version = str(rule_version or "").strip()
        if not fingerprint or not target_key or not rule_version:
            raise ValueError("forecast identity must be non-empty")

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT id FROM session_quality_predictions WHERE fingerprint = ? LIMIT 1",
            (fingerprint,),
        )
        existing = cursor.fetchone()
        created = existing is None
        if existing is None:
            cursor.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM session_quality_predictions WHERE target_key = ?",
                (target_key,),
            )
            revision = int(cursor.fetchone()[0])
            values = (
                fingerprint,
                target_key,
                revision,
                rule_version,
                str(target_date)[:10],
                int(plan_checkpoint_id),
                int(plan_session_index),
                str(planned_session.get("role") or ""),
                str(planned_session.get("sport") or ""),
                float(planned_session.get("tss") or 0.0),
                planned_session.get("duration_minutes"),
                int(forecast["prediction_pct"]),
                str(forecast["prediction_band"]),
                json.dumps(inputs, ensure_ascii=False, default=str),
                json.dumps(evidence, ensure_ascii=False, default=str),
                self.clean_value(recovery_decision_id),
            )
            if created_at is None:
                cursor.execute(
                    '''
                    INSERT INTO session_quality_predictions
                        (fingerprint, target_key, revision, rule_version, target_date,
                         plan_checkpoint_id, plan_session_index, planned_role, planned_sport,
                         planned_tss, planned_duration_minutes, prediction_pct, prediction_band,
                         input_json, evidence_json, recovery_decision_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    values,
                )
            else:
                cursor.execute(
                    '''
                    INSERT INTO session_quality_predictions
                        (fingerprint, target_key, revision, rule_version, target_date,
                         plan_checkpoint_id, plan_session_index, planned_role, planned_sport,
                         planned_tss, planned_duration_minutes, prediction_pct, prediction_band,
                         input_json, evidence_json, recovery_decision_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (*values, str(created_at)),
                )
            prediction_id = int(cursor.lastrowid)
        else:
            prediction_id = int(existing[0])
            if recovery_decision_id is not None:
                cursor.execute(
                    '''
                    UPDATE session_quality_predictions
                    SET recovery_decision_id = COALESCE(recovery_decision_id, ?)
                    WHERE id = ?
                    ''',
                    (int(recovery_decision_id), prediction_id),
                )
        row = self._select_session_quality_prediction(cursor, prediction_id)
        conn.commit()
        conn.close()
        return {"prediction": self._deserialize_session_quality_prediction_row(row), "created": created}

    @staticmethod
    def _select_session_quality_prediction(cursor, prediction_id):
        cursor.execute(
            '''
            SELECT id, fingerprint, target_key, revision, rule_version, target_date,
                   plan_checkpoint_id, plan_session_index, planned_role, planned_sport,
                   planned_tss, planned_duration_minutes, prediction_pct, prediction_band,
                   input_json, evidence_json, recovery_decision_id, status, plan_adherence,
                   quality_rating_1_5, quality_outcome, actual_activity_ids_json,
                   actual_snapshot_json, unscored_reason, brier_score, resolved_at, created_at
            FROM session_quality_predictions
            WHERE id = ?
            LIMIT 1
            ''',
            (int(prediction_id),),
        )
        return cursor.fetchone()

    def get_session_quality_prediction(self, prediction_id):
        conn = self._connect()
        row = self._select_session_quality_prediction(conn.cursor(), prediction_id)
        conn.close()
        return self._deserialize_session_quality_prediction_row(row)

    def get_session_quality_predictions(self, days=30, limit=200, target_key=None):
        cutoff_date = self._cutoff_date(days)
        conn = self._connect()
        cursor = conn.cursor()
        params = [cutoff_date]
        target_clause = ""
        if target_key:
            target_clause = "AND target_key = ?"
            params.append(str(target_key))
        params.append(max(1, int(limit or 1)))
        cursor.execute(
            f'''
            SELECT id, fingerprint, target_key, revision, rule_version, target_date,
                   plan_checkpoint_id, plan_session_index, planned_role, planned_sport,
                   planned_tss, planned_duration_minutes, prediction_pct, prediction_band,
                   input_json, evidence_json, recovery_decision_id, status, plan_adherence,
                   quality_rating_1_5, quality_outcome, actual_activity_ids_json,
                   actual_snapshot_json, unscored_reason, brier_score, resolved_at, created_at
            FROM session_quality_predictions
            WHERE substr(target_date, 1, 10) >= ? {target_clause}
            ORDER BY target_date DESC, target_key ASC, revision ASC
            LIMIT ?
            ''',
            tuple(params),
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._deserialize_session_quality_prediction_row(row) for row in rows]

    def link_session_quality_prediction_decision(self, prediction_id, decision_id):
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE session_quality_predictions
            SET recovery_decision_id = COALESCE(recovery_decision_id, ?)
            WHERE id = ?
            ''',
            (int(decision_id), int(prediction_id)),
        )
        row = self._select_session_quality_prediction(cursor, prediction_id)
        conn.commit()
        conn.close()
        return self._deserialize_session_quality_prediction_row(row)

    def resolve_session_quality_prediction_group(self, target_key, resolutions):
        """Atomically resolve pending revisions for one target without rewriting facts."""
        if not isinstance(resolutions, list) or not resolutions:
            raise ValueError("resolutions must be a non-empty list")
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        for resolution in resolutions:
            status = str(resolution.get("status") or "")
            if status not in {"scored", "unscored"}:
                conn.rollback()
                conn.close()
                raise ValueError("resolution status must be scored or unscored")
            cursor.execute(
                '''
                UPDATE session_quality_predictions
                SET status = ?, plan_adherence = ?, quality_rating_1_5 = ?,
                    quality_outcome = ?, actual_activity_ids_json = ?,
                    actual_snapshot_json = ?, unscored_reason = ?, brier_score = ?,
                    resolved_at = ?
                WHERE id = ? AND target_key = ? AND status = 'pending'
                ''',
                (
                    status,
                    resolution.get("plan_adherence"),
                    resolution.get("quality_rating_1_5"),
                    resolution.get("quality_outcome"),
                    json.dumps(resolution.get("actual_activity_ids") or [], ensure_ascii=False),
                    json.dumps(resolution.get("actual_snapshot") or {}, ensure_ascii=False, default=str),
                    resolution.get("unscored_reason"),
                    resolution.get("brier_score"),
                    resolved_at,
                    int(resolution["id"]),
                    str(target_key),
                ),
            )
        conn.commit()
        conn.close()
        return self.get_session_quality_predictions(days=36500, target_key=target_key)

    @staticmethod
    def _deserialize_session_quality_prediction_row(row):
        if not row:
            return None

        def _json(raw, fallback):
            if not raw:
                return fallback
            try:
                return json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                return fallback

        return {
            'id': row[0],
            'fingerprint': row[1],
            'target_key': row[2],
            'revision': row[3],
            'rule_version': row[4],
            'target_date': row[5],
            'plan_checkpoint_id': row[6],
            'plan_session_index': row[7],
            'planned_session': {
                'date': row[5],
                'index': row[7],
                'role': row[8],
                'sport': row[9],
                'tss': row[10],
                'duration_minutes': row[11],
            },
            'prediction_pct': row[12],
            'prediction_band': row[13],
            'inputs': _json(row[14], {}),
            'evidence': _json(row[15], []),
            'recovery_decision_id': row[16],
            'status': row[17],
            'plan_adherence': row[18],
            'quality_rating_1_5': row[19],
            'quality_outcome': row[20],
            'actual_activity_ids': _json(row[21], []),
            'actual_snapshot': _json(row[22], {}),
            'unscored_reason': row[23],
            'brier_score': row[24],
            'resolved_at': row[25],
            'created_at': row[26],
        }

    def get_activities_by_ids(self, activity_ids):
        ids = [str(value) for value in (activity_ids or []) if str(value or "").strip()]
        if not ids:
            return []
        columns = list(self._ACTIVITY_COLUMN_ORDER)
        placeholders = ", ".join("?" for _ in ids)
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT {', '.join(columns)} FROM activities WHERE activity_id IN ({placeholders})",
            tuple(ids),
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(zip(columns, row)) for row in rows]

    def get_activities_between(self, start_date, end_date):
        columns = list(self._ACTIVITY_COLUMN_ORDER)
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT {', '.join(f'a.{column}' for column in columns)},
                   (
                       SELECT CAST(link.external_id AS TEXT)
                       FROM activity_provider_links AS link
                       WHERE CAST(link.canonical_activity_id AS TEXT) = CAST(a.activity_id AS TEXT)
                         AND link.provider = 'intervals'
                         AND link.external_provider = 'garmin'
                         AND link.external_id IS NOT NULL
                       LIMIT 1
                   ) AS provider_external_id
            FROM activities AS a
            WHERE a.date BETWEEN ? AND ?
            ORDER BY a.date, a.started_at_utc, a.activity_id
            """,
            (str(start_date), str(end_date)),
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(zip([*columns, "provider_external_id"], row)) for row in rows]

    def get_data_coverage_rows(
        self,
        start_date: str,
        end_date: str,
    ) -> dict[str, Any]:
        """Read bounded presence/provenance rows for the coverage service."""
        conn = self._connect()
        try:
            return DataCoverageStore(conn).load(str(start_date), str(end_date))
        finally:
            conn.close()

    @backup_write
    def save_plan_actual_match(
        self,
        payload,
        *,
        require_unsuperseded_match_id=None,
        validate_before_append: Callable[[sqlite3.Connection], None] | None = None,
    ):
        """Append one immutable user match revision, idempotent by fingerprint."""
        required = {
            "fingerprint",
            "target_key",
            "base_checkpoint_id",
            "session_date",
            "match_status",
            "match_method",
            "confidence",
            "planned_snapshot",
            "actual_activity_ids",
            "actual_snapshot",
            "evidence",
            "rule_version",
        }
        missing = sorted(key for key in required if key not in payload)
        if missing:
            raise ValueError(f"plan actual match missing fields: {', '.join(missing)}")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM plan_actual_matches WHERE fingerprint = ? LIMIT 1",
                (str(payload["fingerprint"]),),
            )
            existing = cursor.fetchone()
            if existing:
                conn.commit()
                return self._deserialize_plan_actual_match(existing)
            if validate_before_append is not None:
                validate_before_append(conn)
            if require_unsuperseded_match_id is not None:
                predecessor_id = int(require_unsuperseded_match_id)
                if int(payload.get("supersedes_match_id") or 0) != predecessor_id:
                    raise ValueError("historical match predecessor changed before append")
                cursor.execute(
                    "SELECT id, target_key, revision FROM plan_actual_matches WHERE id = ?",
                    (predecessor_id,),
                )
                predecessor = cursor.fetchone()
                if predecessor is None:
                    raise ValueError("historical match is no longer available")
                cursor.execute(
                    "SELECT MAX(revision) FROM plan_actual_matches WHERE target_key = ?",
                    (str(predecessor[1]),),
                )
                latest_predecessor_revision = cursor.fetchone()[0]
                cursor.execute(
                    "SELECT id FROM plan_actual_matches WHERE supersedes_match_id = ? LIMIT 1",
                    (predecessor_id,),
                )
                successor = cursor.fetchone()
                if (
                    int(latest_predecessor_revision or 0) != int(predecessor[2])
                    or successor is not None
                ):
                    raise ValueError("historical match was already reassigned")
            cursor.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM plan_actual_matches WHERE target_key = ?",
                (str(payload["target_key"]),),
            )
            revision = int(cursor.fetchone()[0])
            cursor.execute(
                '''
                INSERT INTO plan_actual_matches
                    (fingerprint, target_key, revision, supersedes_match_id, session_id,
                     base_checkpoint_id, session_date, match_status, match_method, confidence,
                     planned_snapshot_json, actual_activity_ids_json, actual_snapshot_json,
                     evidence_json, rule_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    str(payload["fingerprint"]),
                    str(payload["target_key"]),
                    revision,
                    payload.get("supersedes_match_id"),
                    payload.get("session_id"),
                    int(payload["base_checkpoint_id"]),
                    str(payload["session_date"]),
                    str(payload["match_status"]),
                    str(payload["match_method"]),
                    float(payload["confidence"]),
                    json.dumps(payload.get("planned_snapshot") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("actual_activity_ids") or [], ensure_ascii=False),
                    json.dumps(payload.get("actual_snapshot") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("evidence") or [], ensure_ascii=False),
                    str(payload["rule_version"]),
                ),
            )
            row_id = cursor.lastrowid
            cursor.execute("SELECT * FROM plan_actual_matches WHERE id = ?", (row_id,))
            row = cursor.fetchone()
            conn.commit()
            return self._deserialize_plan_actual_match(row)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_latest_plan_actual_matches(self, *, start_date, end_date):
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT pam.*
            FROM plan_actual_matches pam
            JOIN (
                SELECT target_key, MAX(revision) AS revision
                FROM plan_actual_matches
                WHERE session_date BETWEEN ? AND ?
                GROUP BY target_key
            ) latest
              ON latest.target_key = pam.target_key AND latest.revision = pam.revision
            ORDER BY pam.session_date, pam.target_key
            ''',
            (str(start_date), str(end_date)),
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._deserialize_plan_actual_match(row) for row in rows]

    def get_plan_actual_match_for_activity(self, activity_id):
        """Resolve the latest plan-actual match that includes ``activity_id`` (#383).

        ``actual_activity_ids_json`` is a JSON array. Cross-target replacement
        revisions may supersede a predecessor that selected the same activity,
        so resolve only effective append-only lineage leaves. Returns the one
        unambiguous matched leaf (with ``planned_snapshot``), or ``None``.
        """
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            WITH RECURSIVE latest_rows AS (
                SELECT pam.*
                FROM plan_actual_matches pam
                JOIN (
                    SELECT target_key, MAX(revision) AS revision
                    FROM plan_actual_matches
                    GROUP BY target_key
                ) latest
                  ON latest.target_key = pam.target_key
                 AND latest.revision = pam.revision
            ),
            lineage(leaf_id, ancestor_id, depth) AS (
                SELECT id, supersedes_match_id, 1
                FROM latest_rows
                WHERE supersedes_match_id IS NOT NULL
                UNION ALL
                SELECT lineage.leaf_id, parent.supersedes_match_id, lineage.depth + 1
                FROM lineage
                JOIN plan_actual_matches parent ON parent.id = lineage.ancestor_id
                WHERE parent.supersedes_match_id IS NOT NULL
                  AND lineage.depth < 100
            ),
            effective_leaves AS (
                SELECT latest_rows.*
                FROM latest_rows
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM lineage
                    WHERE lineage.ancestor_id = latest_rows.id
                )
            )
            SELECT *
            FROM effective_leaves
            WHERE match_status = 'matched'
              AND EXISTS (
                SELECT 1 FROM json_each(effective_leaves.actual_activity_ids_json)
                WHERE json_each.value = ?
              )
            ORDER BY id DESC
            LIMIT 2
            ''',
            (str(activity_id),),
        )
        rows = cursor.fetchall()
        conn.close()
        if len(rows) != 1:
            return None
        return self._deserialize_plan_actual_match(rows[0])

    def get_latest_plan_actual_match_for_session(self, session_id):
        """Return the newest immutable match revision for one session identity."""
        target = str(session_id or "").strip()
        if not target:
            return None
        target_key = f"session:{target}"
        conn = self._connect()
        try:
            row = conn.execute(
                '''
                SELECT *
                FROM plan_actual_matches
                WHERE target_key = ? OR session_id = ?
                ORDER BY
                    CASE WHEN target_key = ? THEN 0 ELSE 1 END,
                    revision DESC,
                    id DESC
                LIMIT 1
                ''',
                (target_key, target, target_key),
            ).fetchone()
        finally:
            conn.close()
        return self._deserialize_plan_actual_match(row)

    def get_plan_actual_match(self, match_id):
        """Return one immutable plan-actual match revision by primary key."""
        if match_id is None:
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM plan_actual_matches WHERE id = ? LIMIT 1",
                (int(match_id),),
            ).fetchone()
        finally:
            conn.close()
        return self._deserialize_plan_actual_match(row)

    def get_checkpoint_data(self, checkpoint_id):
        """Return parsed ``checkpoint_data`` for one planning checkpoint (#383).

        Used by the card read path to recover planned intervals for legacy
        plan-actual matches whose snapshots predate #383-M2. ``None`` when the
        checkpoint is missing or its JSON is unreadable.
        """
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT checkpoint_data FROM planning_checkpoints WHERE id = ?",
                (checkpoint_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None or not row[0]:
            return None
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _deserialize_plan_actual_match(row):
        if not row:
            return None
        def _json(value, fallback):
            try:
                return json.loads(value) if value else fallback
            except (TypeError, json.JSONDecodeError):
                return fallback
        return {
            "id": row[0],
            "fingerprint": row[1],
            "target_key": row[2],
            "revision": row[3],
            "supersedes_match_id": row[4],
            "session_id": row[5],
            "base_checkpoint_id": row[6],
            "session_date": row[7],
            "match_status": row[8],
            "match_method": row[9],
            "confidence": row[10],
            "planned_snapshot": _json(row[11], {}),
            "actual_activity_ids": _json(row[12], []),
            "actual_snapshot": _json(row[13], {}),
            "evidence": _json(row[14], []),
            "rule_version": row[15],
            "created_at": row[16],
        }

    @backup_write
    def save_session_feedback(self, payload):
        """Append an immutable feedback revision, idempotent by client fingerprint."""
        required = {
            "fingerprint", "target_key", "session_id", "match_snapshot",
            "actual_activity_ids", "completion_status", "source",
            "session_end_provenance", "status", "rule_version", "submitted_at",
        }
        missing = sorted(key for key in required if key not in payload)
        if missing:
            raise ValueError(f"session feedback missing fields: {', '.join(missing)}")
        fingerprint = str(payload.get("fingerprint") or "").strip()
        target_key = str(payload.get("target_key") or "").strip()
        session_id = str(payload.get("session_id") or "").strip()
        if not fingerprint or not target_key or not session_id:
            raise ValueError("session feedback identity must be non-empty")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM session_feedback WHERE fingerprint = ? LIMIT 1",
                (fingerprint,),
            )
            existing = cursor.fetchone()
            if existing:
                conn.commit()
                return {
                    "feedback": self._deserialize_session_feedback(existing),
                    "created": False,
                    "conflict": False,
                }
            cursor.execute(
                '''
                SELECT * FROM session_feedback
                WHERE target_key = ?
                ORDER BY revision DESC, id DESC
                LIMIT 1
                ''',
                (target_key,),
            )
            latest = cursor.fetchone()
            if "expected_latest_feedback_id" in payload:
                expected_latest_id = payload.get("expected_latest_feedback_id")
                actual_latest_id = latest[0] if latest else None
                if actual_latest_id != expected_latest_id:
                    conn.commit()
                    return {
                        "feedback": self._deserialize_session_feedback(latest),
                        "created": False,
                        "conflict": True,
                    }
            cursor.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM session_feedback WHERE target_key = ?",
                (target_key,),
            )
            revision = int(cursor.fetchone()[0])
            cursor.execute(
                '''
                INSERT INTO session_feedback
                    (fingerprint, target_key, revision, supersedes_feedback_id, session_id,
                     parent_session_id, match_revision_id, match_snapshot_json,
                     actual_activity_ids_json, completion_status, completion_pct,
                     completion_pct_source, session_rpe_1_10, quality_rating_1_5, note,
                     source, session_end_at_utc, session_end_provenance, status,
                     rule_version, submitted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    fingerprint,
                    target_key,
                    revision,
                    payload.get("supersedes_feedback_id"),
                    session_id,
                    payload.get("parent_session_id"),
                    payload.get("match_revision_id"),
                    json.dumps(payload.get("match_snapshot") or {}, ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(payload.get("actual_activity_ids") or [], ensure_ascii=False),
                    str(payload.get("completion_status") or ""),
                    payload.get("completion_pct"),
                    payload.get("completion_pct_source"),
                    payload.get("session_rpe_1_10"),
                    payload.get("quality_rating_1_5"),
                    self.clean_value(payload.get("note")),
                    str(payload.get("source") or ""),
                    payload.get("session_end_at_utc"),
                    str(payload.get("session_end_provenance") or ""),
                    str(payload.get("status") or "active"),
                    str(payload.get("rule_version") or ""),
                    str(payload.get("submitted_at") or ""),
                ),
            )
            row_id = int(cursor.lastrowid)
            cursor.execute("SELECT * FROM session_feedback WHERE id = ?", (row_id,))
            row = cursor.fetchone()
            AthleteFeedbackFactStore(conn, self.clean_value).append_from_feedback(
                self._deserialize_session_feedback(row)
            )
            conn.commit()
            return {
                "feedback": self._deserialize_session_feedback(row),
                "created": True,
                "conflict": False,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_session_feedback(self, feedback_id):
        conn = self._connect()
        row = conn.execute(
            "SELECT * FROM session_feedback WHERE id = ? LIMIT 1",
            (int(feedback_id),),
        ).fetchone()
        conn.close()
        return self._deserialize_session_feedback(row)

    def get_session_feedback_by_fingerprint(self, fingerprint):
        conn = self._connect()
        row = conn.execute(
            "SELECT * FROM session_feedback WHERE fingerprint = ? LIMIT 1",
            (str(fingerprint),),
        ).fetchone()
        conn.close()
        return self._deserialize_session_feedback(row)

    def get_session_feedback_history(self, session_id):
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM session_feedback WHERE session_id = ? ORDER BY revision, id",
            (str(session_id),),
        ).fetchall()
        conn.close()
        return [self._deserialize_session_feedback(row) for row in rows]

    def get_active_feedback_for_match(self, match_revision_id):
        """Active feedback revisions linked to one match revision (#405).

        Used by the unmatch flow to tombstone feedback derived from a canceled
        match so its evaluations stop contaminating results.
        """
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM session_feedback "
            "WHERE match_revision_id = ? AND status = 'active'",
            (int(match_revision_id),),
        ).fetchall()
        conn.close()
        return [self._deserialize_session_feedback(row) for row in rows]

    def get_latest_session_feedback(self, session_id):
        conn = self._connect()
        row = conn.execute(
            '''
            SELECT * FROM session_feedback
            WHERE session_id = ?
            ORDER BY revision DESC, id DESC
            LIMIT 1
            ''',
            (str(session_id),),
        ).fetchone()
        conn.close()
        return self._deserialize_session_feedback(row)

    def get_latest_session_feedbacks(self, *, start_date=None, end_date=None):
        conn = self._connect()
        clauses = []
        params = []
        if start_date is not None:
            clauses.append("substr(sf.submitted_at, 1, 10) >= ?")
            params.append(str(start_date)[:10])
        if end_date is not None:
            clauses.append("substr(sf.submitted_at, 1, 10) <= ?")
            params.append(str(end_date)[:10])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f'''
            SELECT sf.*
            FROM session_feedback sf
            JOIN (
                SELECT target_key, MAX(revision) AS revision
                FROM session_feedback
                GROUP BY target_key
            ) latest
              ON latest.target_key = sf.target_key AND latest.revision = sf.revision
            {where}
            ORDER BY sf.submitted_at DESC, sf.id DESC
            ''',
            tuple(params),
        ).fetchall()
        conn.close()
        return [self._deserialize_session_feedback(row) for row in rows]

    def get_latest_athlete_feedback_fact(self, session_id):
        """Return the newest durable feedback fact for one planned session."""
        conn = self._connect()
        try:
            return AthleteFeedbackFactStore(conn, self.clean_value).get_latest(
                f"session:{session_id}"
            )
        finally:
            conn.close()

    def get_athlete_feedback_fact_history(self, session_id):
        """Return durable feedback facts in append order for one session."""
        conn = self._connect()
        try:
            return AthleteFeedbackFactStore(conn, self.clean_value).get_history(
                f"session:{session_id}"
            )
        finally:
            conn.close()

    @staticmethod
    def _deserialize_session_feedback(row):
        if not row:
            return None
        def _json(value, fallback):
            try:
                return json.loads(value) if value else fallback
            except (TypeError, json.JSONDecodeError):
                return fallback
        return {
            "id": row[0],
            "fingerprint": row[1],
            "target_key": row[2],
            "revision": row[3],
            "supersedes_feedback_id": row[4],
            "session_id": row[5],
            "parent_session_id": row[6],
            "match_revision_id": row[7],
            "match_snapshot": _json(row[8], {}),
            "actual_activity_ids": _json(row[9], []),
            "completion_status": row[10],
            "completion_pct": row[11],
            "completion_pct_source": row[12],
            "session_rpe_1_10": row[13],
            "quality_rating_1_5": row[14],
            "note": row[15],
            "source": row[16],
            "provenance_label": "athlete-entered" if row[16] == "user_web" else "admin-entered",
            "session_end_at_utc": row[17],
            "session_end_provenance": row[18],
            "status": row[19],
            "rule_version": row[20],
            "submitted_at": row[21],
            "created_at": row[22],
        }

    def save_session_feedback_prompt_event(self, payload):
        required = {"fingerprint", "target_key", "session_id", "event", "source", "rule_version"}
        missing = sorted(key for key in required if key not in payload)
        if missing:
            raise ValueError(f"session feedback prompt event missing fields: {', '.join(missing)}")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute(
                '''
                INSERT OR IGNORE INTO session_feedback_prompt_events
                    (fingerprint, target_key, session_id, prompt_fingerprint,
                     event, reason, source, rule_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    str(payload["fingerprint"]), str(payload["target_key"]),
                    str(payload["session_id"]), payload.get("prompt_fingerprint"),
                    str(payload["event"]),
                    self.clean_value(payload.get("reason")), str(payload["source"]),
                    str(payload["rule_version"]),
                ),
            )
            created = cursor.rowcount == 1
            row = cursor.execute(
                '''
                SELECT id, fingerprint, target_key, session_id, prompt_fingerprint,
                       event, reason, source, rule_version, created_at
                FROM session_feedback_prompt_events
                WHERE fingerprint = ?
                ''',
                (str(payload["fingerprint"]),),
            ).fetchone()
            conn.commit()
            return {"event": self._deserialize_session_feedback_prompt_event(row), "created": created}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_latest_session_feedback_prompt_events(self):
        conn = self._connect()
        rows = conn.execute(
            '''
            SELECT event.id, event.fingerprint, event.target_key, event.session_id,
                   event.prompt_fingerprint, event.event, event.reason, event.source,
                   event.rule_version, event.created_at
            FROM session_feedback_prompt_events event
            JOIN (
                SELECT session_id, MAX(id) AS id
                FROM session_feedback_prompt_events
                GROUP BY session_id
            ) latest ON latest.id = event.id
            ORDER BY event.id DESC
            '''
        ).fetchall()
        conn.close()
        return [self._deserialize_session_feedback_prompt_event(row) for row in rows]

    @staticmethod
    def _deserialize_session_feedback_prompt_event(row):
        if not row:
            return None
        return {
            "id": row[0], "fingerprint": row[1], "target_key": row[2],
            "session_id": row[3], "prompt_fingerprint": row[4],
            "event": row[5], "reason": row[6],
            "source": row[7], "rule_version": row[8], "created_at": row[9],
        }

    def save_session_quality_evaluation(self, payload):
        """Append one immutable evaluation revision for a forecast prediction."""
        required = {
            "fingerprint", "target_key", "prediction_id", "prediction_target_key",
            "feedback_id", "status", "evidence", "rule_version",
        }
        missing = sorted(key for key in required if key not in payload)
        if missing:
            raise ValueError(f"session quality evaluation missing fields: {', '.join(missing)}")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM session_quality_evaluations WHERE fingerprint = ? LIMIT 1",
                (str(payload["fingerprint"]),),
            )
            existing = cursor.fetchone()
            if existing:
                conn.commit()
                return {"evaluation": self._deserialize_session_quality_evaluation(existing), "created": False}
            cursor.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM session_quality_evaluations WHERE target_key = ?",
                (str(payload["target_key"]),),
            )
            revision = int(cursor.fetchone()[0])
            cursor.execute(
                '''
                INSERT INTO session_quality_evaluations
                    (fingerprint, target_key, revision, supersedes_evaluation_id,
                     prediction_id, prediction_target_key, feedback_id, match_revision_id,
                     status, plan_adherence, quality_rating_1_5, quality_outcome,
                     unscored_reason, brier_score, evidence_json, rule_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    str(payload["fingerprint"]), str(payload["target_key"]), revision,
                    payload.get("supersedes_evaluation_id"), int(payload["prediction_id"]),
                    str(payload["prediction_target_key"]), int(payload["feedback_id"]),
                    payload.get("match_revision_id"), str(payload["status"]),
                    payload.get("plan_adherence"), payload.get("quality_rating_1_5"),
                    payload.get("quality_outcome"), payload.get("unscored_reason"),
                    payload.get("brier_score"),
                    json.dumps(payload.get("evidence") or {}, ensure_ascii=False, sort_keys=True, default=str),
                    str(payload["rule_version"]),
                ),
            )
            row_id = int(cursor.lastrowid)
            row = cursor.execute(
                "SELECT * FROM session_quality_evaluations WHERE id = ?", (row_id,)
            ).fetchone()
            conn.commit()
            return {"evaluation": self._deserialize_session_quality_evaluation(row), "created": True}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_latest_session_quality_evaluations(self, prediction_ids=None):
        ids = [int(value) for value in (prediction_ids or [])]
        where = ""
        params = []
        if ids:
            placeholders = ", ".join("?" for _ in ids)
            where = f"WHERE prediction_id IN ({placeholders})"
            params.extend(ids)
        conn = self._connect()
        rows = conn.execute(
            f'''
            SELECT evaluation.*
            FROM session_quality_evaluations evaluation
            JOIN (
                SELECT target_key, MAX(revision) AS revision
                FROM session_quality_evaluations
                {where}
                GROUP BY target_key
            ) latest
              ON latest.target_key = evaluation.target_key
             AND latest.revision = evaluation.revision
            ORDER BY evaluation.prediction_id, evaluation.revision
            ''',
            tuple(params),
        ).fetchall()
        conn.close()
        return [self._deserialize_session_quality_evaluation(row) for row in rows]

    def get_session_quality_evaluations(self, *, prediction_ids=None, feedback_ids=None):
        clauses = []
        params = []
        for column, values in (
            ("prediction_id", prediction_ids or []),
            ("feedback_id", feedback_ids or []),
        ):
            normalized = [int(value) for value in values]
            if normalized:
                placeholders = ", ".join("?" for _ in normalized)
                clauses.append(f"{column} IN ({placeholders})")
                params.extend(normalized)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        rows = conn.execute(
            f'''
            SELECT * FROM session_quality_evaluations
            {where}
            ORDER BY prediction_id, revision, id
            ''',
            tuple(params),
        ).fetchall()
        conn.close()
        return [self._deserialize_session_quality_evaluation(row) for row in rows]

    @staticmethod
    def _deserialize_session_quality_evaluation(row):
        if not row:
            return None
        try:
            evidence = json.loads(row[15]) if row[15] else {}
        except (TypeError, json.JSONDecodeError):
            evidence = {}
        return {
            "id": row[0], "fingerprint": row[1], "target_key": row[2],
            "revision": row[3], "supersedes_evaluation_id": row[4],
            "prediction_id": row[5], "prediction_target_key": row[6],
            "feedback_id": row[7], "match_revision_id": row[8],
            "status": row[9], "plan_adherence": row[10],
            "quality_rating_1_5": row[11], "quality_outcome": row[12],
            "unscored_reason": row[13], "brier_score": row[14],
            "evidence": evidence, "rule_version": row[16], "created_at": row[17],
        }

    def save_coach_proposal(
        self,
        action,
        params,
        preview,
        chat_id=None,
        message_id=None,
        date=None,
        source=None,
        source_key=None,
        active_key=None,
        decision_event_id=None,
    ):
        """Сохраняет pending-предложение коуча, требующее approve/reject."""
        allowed_actions = {
            "build_plan",
            "adjust_plan",
            "recovery_replan",
            "create_plan_constraint",
            "retract_plan_constraint",
            "repair_plan_day",
        }
        action = str(action or "").strip()
        if action not in allowed_actions:
            raise ValueError(f"action must be one of {sorted(allowed_actions)}")
        if not isinstance(params, dict):
            raise ValueError("params must be a dict")
        if not isinstance(preview, dict):
            raise ValueError("preview must be a dict")

        if date is None:
            date = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        elif isinstance(date, datetime):
            date = date.replace(microsecond=0).isoformat()
        else:
            date = str(date)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            saved = self._insert_coach_proposal(
                conn, action=action, params=params, preview=preview, date=date,
                chat_id=chat_id, message_id=message_id, source=source, source_key=source_key,
                active_key=active_key, decision_event_id=decision_event_id,
            )
            if action == "build_plan" and params.get("preview_id"):
                from data.planning_build_preview_store import bind_coach_preview
                bind_coach_preview(conn, saved, now=datetime.now(timezone.utc))
            conn.commit()
            return saved
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _insert_coach_proposal(
        self, conn, *, action, params, preview, date, chat_id, message_id,
        source, source_key, active_key, decision_event_id,
    ):
        """Existing insert/dedup semantics on the caller's transaction."""
        cursor = conn.cursor()
        base_checkpoint_id = self._optional_int(
            params.get("base_checkpoint_id", preview.get("base_checkpoint_id"))
        )
        values = (
            self.clean_value(date),
            self.clean_value(action),
            json.dumps(params, ensure_ascii=False, default=str),
            json.dumps(preview, ensure_ascii=False, default=str),
            self.clean_value(chat_id),
            self.clean_value(message_id),
            self.clean_value(source),
            self.clean_value(source_key),
            self.clean_value(active_key),
            self.clean_value(decision_event_id),
            base_checkpoint_id,
        )
        if source_key or active_key:
            cursor.execute(
                '''
                INSERT OR IGNORE INTO coach_proposals
                    (date, action, status, params_json, preview_json, chat_id, message_id,
                     source, source_key, active_key, decision_event_id, base_checkpoint_id)
                VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                values,
            )
            row = None
            if source_key:
                cursor.execute(
                    '''
                    SELECT id
                    FROM coach_proposals
                    WHERE source_key = ?
                    LIMIT 1
                    ''',
                    (self.clean_value(source_key),),
                )
                row = cursor.fetchone()
            if row is None and active_key:
                cursor.execute(
                    '''
                    SELECT id
                    FROM coach_proposals
                    WHERE active_key = ? AND status IN ('pending', 'applying')
                    LIMIT 1
                    ''',
                    (self.clean_value(active_key),),
                )
                row = cursor.fetchone()
            if row is None:
                raise RuntimeError("proposal insert was ignored without an idempotency match")
            proposal_id = row[0]
        else:
            cursor.execute(
                '''
                INSERT INTO coach_proposals
                    (date, action, status, params_json, preview_json, chat_id, message_id,
                     source, source_key, active_key, decision_event_id, base_checkpoint_id)
                VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                values,
            )
            proposal_id = cursor.lastrowid
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals
            WHERE id = ?
            ''',
            (proposal_id,),
        )
        row = cursor.fetchone()
        return self._deserialize_coach_proposal_row(row)

    def update_coach_proposal_preview(self, proposal_id, preview):
        """Обновляет preview ещё pending-предложения (идемпотентный пересчёт
        RecoveryReplan v2 не должен плодить строки — только освежать превью)."""
        if not isinstance(preview, dict):
            raise ValueError("preview must be a dict")
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE coach_proposals
            SET preview_json = ?
            WHERE id = ? AND status = 'pending'
            ''',
            (json.dumps(preview, ensure_ascii=False, default=str), int(proposal_id)),
        )
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals
            WHERE id = ?
            ''',
            (int(proposal_id),),
        )
        row = cursor.fetchone()
        conn.commit()
        conn.close()
        return self._deserialize_coach_proposal_row(row)

    def supersede_pending_recovery_proposals(
        self,
        plan_checkpoint_id,
        *,
        evidence_fingerprint,
        evidence_revision=None,
        except_proposal_id=None,
    ):
        """Expire cards only when the caller still owns the evidence head."""
        checkpoint_id = int(plan_checkpoint_id)
        expected_fingerprint = str(evidence_fingerprint or "")
        expected_revision = self._optional_int(evidence_revision)
        resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        result_json = json.dumps(
            {
                "reason": "superseded_by_newer_recovery_evidence",
                "evidence_fingerprint": expected_fingerprint,
                "evidence_revision": expected_revision,
            },
            ensure_ascii=False,
        )
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            '''
            SELECT revision, fingerprint
            FROM recovery_evidence_heads
            WHERE plan_checkpoint_id = ?
            ''',
            (checkpoint_id,),
        )
        head = cursor.fetchone()
        owns_head = bool(
            head
            and str(head[1]) == expected_fingerprint
            and (expected_revision is None or int(head[0]) == expected_revision)
        )
        if not owns_head:
            conn.commit()
            conn.close()
            return 0
        query = '''
            UPDATE coach_proposals
            SET status = 'superseded', result_json = ?, error = NULL, resolved_at = ?
            WHERE action = 'recovery_replan'
              AND status = 'pending'
              AND base_checkpoint_id = ?
        '''
        params = [result_json, resolved_at, checkpoint_id]
        if except_proposal_id is not None:
            query += " AND id != ?"
            params.append(int(except_proposal_id))
        cursor.execute(query, tuple(params))
        changed = int(cursor.rowcount)
        conn.commit()
        conn.close()
        return changed

    def publish_current_recovery_proposal(
        self,
        *,
        params,
        preview,
        source_key,
        active_key,
        decision_id,
        date=None,
        decision_event_id=None,
    ):
        """Atomically publish/reuse a proposal owned by the evidence head."""
        if not isinstance(params, dict) or not isinstance(preview, dict):
            raise ValueError("params and preview must be dicts")
        checkpoint_id = self._optional_int(params.get("base_checkpoint_id"))
        expected_fingerprint = str(params.get("evidence_fingerprint") or "")
        expected_revision = self._optional_int(params.get("evidence_revision"))
        if checkpoint_id is None or not expected_fingerprint or expected_revision is None:
            raise ValueError("current recovery evidence ownership is required")
        if date is None:
            date = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        elif isinstance(date, datetime):
            date = date.replace(microsecond=0).isoformat()
        else:
            date = str(date)

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        from data.planning_cycle_writes import guard_write
        from models.planning_build_confirmation import PlanningBuildPreviewError
        try:
            guard_write(conn, params.get("cycle_context"))
        except PlanningBuildPreviewError:
            conn.rollback()
            conn.close()
            return {"state": "stale_evidence", "proposal": None}
        cursor.execute(
            '''
            SELECT revision, fingerprint, outcome
            FROM recovery_evidence_heads
            WHERE plan_checkpoint_id = ?
            ''',
            (checkpoint_id,),
        )
        head = cursor.fetchone()
        owns_conflict = bool(
            head
            and int(head[0]) == expected_revision
            and str(head[1]) == expected_fingerprint
            and str(head[2]) == "conflict"
        )
        if not owns_conflict:
            conn.commit()
            conn.close()
            return {"state": "stale_evidence", "proposal": None}

        proposal_columns = '''
            id, date, action, status, params_json, preview_json, result_json,
            error, chat_id, message_id, resolved_at, created_at, source, source_key,
            active_key, decision_event_id, base_checkpoint_id,
            applied_checkpoint_id, rollback_checkpoint_id
        '''
        serialized_params = json.dumps(params, ensure_ascii=False, default=str)
        serialized_preview = json.dumps(preview, ensure_ascii=False, default=str)
        cursor.execute(
            f"SELECT {proposal_columns} FROM coach_proposals "
            "WHERE source_key = ? LIMIT 1",
            (self.clean_value(source_key),),
        )
        existing = self._deserialize_coach_proposal_row(cursor.fetchone())
        if existing is not None:
            if existing.get("status") == "applying":
                conn.commit()
                conn.close()
                return {
                    "state": "in_flight",
                    "proposal": None,
                    "blocking_proposal": existing,
                }
            if existing.get("status") != "pending":
                conn.commit()
                conn.close()
                return {"state": "terminal", "proposal": existing}
            cursor.execute(
                '''
                UPDATE coach_proposals
                SET params_json = ?, preview_json = ?,
                    base_checkpoint_id = COALESCE(?, base_checkpoint_id)
                WHERE id = ? AND status = 'pending'
                ''',
                (
                    serialized_params,
                    serialized_preview,
                    checkpoint_id,
                    int(existing["id"]),
                ),
            )
            cursor.execute(
                "UPDATE recovery_decisions SET proposal_id = ? WHERE id = ?",
                (int(existing["id"]), int(decision_id)),
            )
            proposal_id = int(existing["id"])
        else:
            cursor.execute(
                f"SELECT {proposal_columns} FROM coach_proposals "
                "WHERE active_key = ? AND status IN ('pending', 'applying') LIMIT 1",
                (self.clean_value(active_key),),
            )
            active = self._deserialize_coach_proposal_row(cursor.fetchone())
            if active is not None and active.get("status") == "applying":
                conn.commit()
                conn.close()
                return {
                    "state": "in_flight",
                    "proposal": None,
                    "blocking_proposal": active,
                }

            resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
            result_json = json.dumps(
                {
                    "reason": "superseded_by_newer_recovery_evidence",
                    "evidence_fingerprint": expected_fingerprint,
                    "evidence_revision": expected_revision,
                },
                ensure_ascii=False,
            )
            if active is not None:
                cursor.execute(
                    '''
                    UPDATE coach_proposals
                    SET status = 'superseded', result_json = ?, error = NULL,
                        resolved_at = ?
                    WHERE id = ? AND status = 'pending'
                    ''',
                    (result_json, resolved_at, int(active["id"])),
                )
            cursor.execute(
                '''
                INSERT INTO coach_proposals
                    (date, action, status, params_json, preview_json, source,
                     source_key, active_key, decision_event_id, base_checkpoint_id)
                VALUES (?, 'recovery_replan', 'pending', ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    self.clean_value(date),
                    serialized_params,
                    serialized_preview,
                    "recovery_replan",
                    self.clean_value(source_key),
                    self.clean_value(active_key),
                    self.clean_value(decision_event_id),
                    checkpoint_id,
                ),
            )
            proposal_id = int(cursor.lastrowid)
            cursor.execute(
                "UPDATE recovery_decisions SET proposal_id = ? WHERE id = ?",
                (proposal_id, int(decision_id)),
            )

        resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        result_json = json.dumps(
            {
                "reason": "superseded_by_newer_recovery_evidence",
                "evidence_fingerprint": expected_fingerprint,
                "evidence_revision": expected_revision,
            },
            ensure_ascii=False,
        )
        cursor.execute(
            '''
            UPDATE coach_proposals
            SET status = 'superseded', result_json = ?, error = NULL, resolved_at = ?
            WHERE action = 'recovery_replan'
              AND status = 'pending'
              AND base_checkpoint_id = ?
              AND id != ?
            ''',
            (result_json, resolved_at, checkpoint_id, proposal_id),
        )
        cursor.execute(
            f"SELECT {proposal_columns} FROM coach_proposals WHERE id = ?",
            (proposal_id,),
        )
        proposal = self._deserialize_coach_proposal_row(cursor.fetchone())
        conn.commit()
        conn.close()
        return {"state": "published", "proposal": proposal}

    @staticmethod
    def _version_compatible(
        stamp, current_rule_version, compatible_rule_versions=()
    ) -> bool:
        """Proposal provenance is claimable only under compatible rules (AC6).

        A missing stamp (legacy proposal created before version-qualified
        ownership) is always incompatible: it cannot prove which rules produced
        its preview.
        """
        text = str(stamp or "").strip()
        if not text:
            return False
        allowed = {str(current_rule_version or "").strip()}
        allowed.update(str(item).strip() for item in compatible_rule_versions or ())
        allowed.discard("")
        return text in allowed

    def _supersede_proposal_row(self, cursor, proposal_id, result_payload):
        """Mark one pending proposal superseded and return its fresh row."""
        resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        cursor.execute(
            '''
            UPDATE coach_proposals
            SET status = 'superseded', result_json = ?, error = NULL, resolved_at = ?
            WHERE id = ? AND status = 'pending'
            ''',
            (
                json.dumps(result_payload, ensure_ascii=False),
                resolved_at,
                int(proposal_id),
            ),
        )
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals WHERE id = ?
            ''',
            (int(proposal_id),),
        )
        return self._deserialize_coach_proposal_row(cursor.fetchone())

    def supersede_incompatible_recovery_proposals(
        self, current_rule_version, *, compatible_rule_versions=()
    ):
        """Expire pending recovery cards produced by incompatible rules.

        Runs under the same write lock as claim/publication and never touches
        `applying` proposals or the evidence head, so the #552 policy for
        transient `data_gap` stays intact (issue #557 M4).
        """
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            '''
            SELECT id, params_json
            FROM coach_proposals
            WHERE action = 'recovery_replan' AND status = 'pending'
            '''
        )
        rows = cursor.fetchall()
        superseded: list[int] = []
        for proposal_id, params_json in rows:
            try:
                params = json.loads(params_json or "{}")
            except (TypeError, json.JSONDecodeError):
                params = {}
            if not isinstance(params, dict):
                params = {}
            if self._version_compatible(
                params.get("rule_version"),
                current_rule_version,
                compatible_rule_versions,
            ):
                continue
            self._supersede_proposal_row(
                cursor,
                proposal_id,
                {
                    "reason": "superseded_by_rule_version_change",
                    "obsolete_rule_version": params.get("rule_version") or None,
                    "current_rule_version": str(current_rule_version or "") or None,
                },
            )
            superseded.append(int(proposal_id))
        conn.commit()
        conn.close()
        return len(superseded)

    def claim_current_recovery_proposal(
        self, proposal_id, *, current_rule_version, compatible_rule_versions=()
    ):
        """Atomically claim a proposal only while its complete evidence is latest.

        `data_gap` rows are deliberately ignored: missing evidence cannot revoke
        the last complete conflict. The write lock orders this claim against a
        concurrently persisted recovery decision. Version-qualified ownership is
        checked independently of the head, so an old-rule proposal cannot be
        applied even when the head still holds its conflict (issue #557 M4).
        """
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals WHERE id = ? LIMIT 1
            ''',
            (int(proposal_id),),
        )
        row = cursor.fetchone()
        proposal = self._deserialize_coach_proposal_row(row)
        if proposal is None:
            conn.commit()
            conn.close()
            return {"state": "missing", "proposal": None}
        if proposal.get("status") != "pending":
            conn.commit()
            conn.close()
            return {"state": "not_pending", "proposal": proposal}

        params = proposal.get("params") or {}
        if not self._version_compatible(
            params.get("rule_version"), current_rule_version, compatible_rule_versions
        ):
            updated = self._supersede_proposal_row(
                cursor,
                proposal_id,
                {
                    "reason": "superseded_by_rule_version_change",
                    "obsolete_rule_version": params.get("rule_version") or None,
                    "current_rule_version": str(current_rule_version or "") or None,
                },
            )
            conn.commit()
            conn.close()
            return {"state": "superseded", "proposal": updated}

        expected = str((proposal.get("params") or {}).get("evidence_fingerprint") or "")
        expected_revision = self._optional_int(
            (proposal.get("params") or {}).get("evidence_revision")
        )
        checkpoint_id = self._optional_int(
            (proposal.get("params") or {}).get("base_checkpoint_id")
        )
        cursor.execute(
            '''
            SELECT fingerprint, outcome, revision
            FROM recovery_evidence_heads
            WHERE plan_checkpoint_id = ?
            ''',
            (checkpoint_id,),
        )
        evidence = cursor.fetchone()
        evidence_current = bool(
            expected
            and evidence
            and str(evidence[0]) == expected
            and str(evidence[1]) == "conflict"
            and expected_revision is not None
            and int(evidence[2]) == expected_revision
        )
        if not evidence_current:
            updated = self._supersede_proposal_row(
                cursor,
                proposal_id,
                {
                    "reason": "superseded_by_newer_recovery_evidence",
                    "expected_evidence_fingerprint": expected or None,
                    "latest_evidence_fingerprint": str(evidence[0]) if evidence else None,
                    "expected_evidence_revision": expected_revision,
                    "latest_evidence_revision": int(evidence[2]) if evidence else None,
                },
            )
            conn.commit()
            conn.close()
            return {"state": "superseded", "proposal": updated}

        cursor.execute(
            "UPDATE coach_proposals SET status = 'applying' WHERE id = ? AND status = 'pending'",
            (int(proposal_id),),
        )
        claimed = cursor.rowcount == 1
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals WHERE id = ?
            ''',
            (int(proposal_id),),
        )
        updated = self._deserialize_coach_proposal_row(cursor.fetchone())
        conn.commit()
        conn.close()
        return {"state": "claimed" if claimed else "not_pending", "proposal": updated}

    def get_coach_proposal(self, proposal_id):
        """Возвращает одно предложение коуча по id или None."""
        if proposal_id is None:
            return None
        conn = self._connect()
        try:
            return self._get_coach_proposal(conn, proposal_id)
        finally:
            conn.close()

    def _get_coach_proposal(self, conn, proposal_id):
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals
            WHERE id = ?
            LIMIT 1
            ''',
            (int(proposal_id),),
        )
        row = cursor.fetchone()
        return self._deserialize_coach_proposal_row(row)

    def get_coach_proposals(self, days=30, status=None, limit=100):
        """Возвращает предложения коуча за последние N дней, новые первыми."""
        cutoff_date = self._cutoff_date(days)
        conn = self._connect()
        cursor = conn.cursor()
        if status:
            cursor.execute(
                '''
                SELECT id, date, action, status, params_json, preview_json, result_json,
                       error, chat_id, message_id, resolved_at, created_at, source, source_key,
                       active_key, decision_event_id, base_checkpoint_id,
                       applied_checkpoint_id, rollback_checkpoint_id
                FROM coach_proposals
                WHERE substr(date, 1, 10) >= ? AND status = ?
                ORDER BY date DESC, id DESC
                LIMIT ?
                ''',
                (cutoff_date, str(status), max(1, int(limit or 1))),
            )
        else:
            cursor.execute(
                '''
                SELECT id, date, action, status, params_json, preview_json, result_json,
                       error, chat_id, message_id, resolved_at, created_at, source, source_key,
                       active_key, decision_event_id, base_checkpoint_id,
                       applied_checkpoint_id, rollback_checkpoint_id
                FROM coach_proposals
                WHERE substr(date, 1, 10) >= ?
                ORDER BY date DESC, id DESC
                LIMIT ?
                ''',
                (cutoff_date, max(1, int(limit or 1))),
            )
        rows = cursor.fetchall()
        conn.close()
        return [self._deserialize_coach_proposal_row(row) for row in rows]

    @backup_write
    def update_coach_proposal_status(self, proposal_id, status, result=None, error=None):
        """Обновляет lifecycle proposal: approved/rejected/failed."""
        allowed_statuses = {
            "pending", "approved", "rejected", "failed", "rolled_back", "superseded"
        }
        status = str(status or "").strip()
        if status not in allowed_statuses:
            raise ValueError(f"status must be one of {sorted(allowed_statuses)}")

        resolved_at = None
        if status != "pending":
            resolved_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

        result_json = None
        if result is not None:
            result_json = json.dumps(result, ensure_ascii=False, default=str)

        lineage_result = result if status == "approved" and isinstance(result, dict) else {}
        base_checkpoint_id = self._optional_int(lineage_result.get("base_checkpoint_id"))
        applied_checkpoint_id = self._optional_int(
            lineage_result.get("applied_checkpoint_id", lineage_result.get("plan_id"))
        )
        rollback_checkpoint_id = self._optional_int(
            lineage_result.get("rollback_checkpoint_id")
        )

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE coach_proposals
            SET status = ?, result_json = ?, error = ?, resolved_at = ?,
                base_checkpoint_id = COALESCE(base_checkpoint_id, ?),
                applied_checkpoint_id = COALESCE(applied_checkpoint_id, ?),
                rollback_checkpoint_id = COALESCE(rollback_checkpoint_id, ?)
            WHERE id = ?
            ''',
            (
                self.clean_value(status),
                result_json,
                self.clean_value(error),
                self.clean_value(resolved_at),
                base_checkpoint_id,
                applied_checkpoint_id,
                rollback_checkpoint_id,
                int(proposal_id),
            ),
        )
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals
            WHERE id = ?
            ''',
            (int(proposal_id),),
        )
        row = cursor.fetchone()
        conn.commit()
        conn.close()
        return self._deserialize_coach_proposal_row(row)

    @backup_write
    def transition_coach_proposal_status(self, proposal_id, from_status, to_status):
        """Атомарно захватывает proposal для apply/rollback без двойной мутации."""
        allowed = {
            ("pending", "applying"),
            ("applying", "pending"),
            ("pending", "rejected"),
            ("approved", "rolling_back"),
            ("rolling_back", "approved"),
        }
        transition = (str(from_status), str(to_status))
        if transition not in allowed:
            raise ValueError(f"unsupported proposal transition: {transition}")

        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE coach_proposals
            SET status = ?
            WHERE id = ? AND status = ?
            ''',
            (transition[1], int(proposal_id), transition[0]),
        )
        claimed = cursor.rowcount == 1
        cursor.execute(
            '''
            SELECT id, date, action, status, params_json, preview_json, result_json,
                   error, chat_id, message_id, resolved_at, created_at, source, source_key,
                   active_key, decision_event_id, base_checkpoint_id,
                   applied_checkpoint_id, rollback_checkpoint_id
            FROM coach_proposals
            WHERE id = ?
            ''',
            (int(proposal_id),),
        )
        row = cursor.fetchone()
        conn.commit()
        conn.close()
        return self._deserialize_coach_proposal_row(row) if claimed else None

    def get_approved_recovery_replan_deliveries(self):
        """Successful plan deliveries from the ledger plus legacy proposals.

        Used by the card to flag "план перепланирован после доставки" — the
        athlete may have trained by the previously delivered plan version.
        Includes rolled_back proposals: their delivery restored an earlier
        version, which is real delivery history (review #410 P2). Returns
        ``[{proposal_id, created_at, checkpoint_id, dates, status}]``.
        """
        deliveries = self.get_intervals_plan_deliveries(successful_only=True)
        seen = {
            (
                item.get("checkpoint_id"),
                tuple(item.get("dates") or []),
                item.get("status"),
            )
            for item in deliveries
        }
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT id, created_at, result_json
                FROM coach_proposals
                WHERE action = 'recovery_replan'
                  AND status IN ('approved', 'rolled_back')
                ORDER BY id
                """
            ).fetchall()
        finally:
            conn.close()
        for row in rows:
            if not row[2]:
                continue
            try:
                result = json.loads(row[2])
            except (TypeError, ValueError):
                continue
            delivery = result.get("delivery") if isinstance(result, dict) else None
            if not isinstance(delivery, dict) or delivery.get("status") != "success":
                continue
            item = {
                "proposal_id": row[0],
                "created_at": row[1],
                "checkpoint_id": delivery.get("checkpoint_id"),
                "dates": list(delivery.get("dates") or []),
                "status": str(delivery.get("status") or ""),
                "source": "recovery_proposal_legacy",
            }
            identity = (
                item["checkpoint_id"],
                tuple(item["dates"]),
                item["status"],
            )
            if identity not in seen:
                deliveries.append(item)
                seen.add(identity)
        return deliveries

    def save_intervals_plan_delivery(
        self, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Append one idempotent, sanitized Intervals plan-delivery event."""
        dates = sorted({str(value)[:10] for value in (payload.get("dates") or [])})
        provider_event_ids = sorted(
            {
                str(value)
                for value in (payload.get("provider_event_ids") or [])
                if value is not None
            }
        )

        def _count(name):
            try:
                return max(0, int(payload.get(name) or 0))
            except (TypeError, ValueError):
                return 0

        checkpoint_id = payload.get("checkpoint_id")
        try:
            checkpoint_id = int(checkpoint_id) if checkpoint_id is not None else None
        except (TypeError, ValueError):
            checkpoint_id = None
        event = {
            "source": str(payload.get("source") or "unknown"),
            "checkpoint_id": checkpoint_id,
            "dates": dates,
            "status": str(payload.get("status") or "unknown"),
            "provider_event_ids": provider_event_ids,
            "desired_count": _count("desired_count"),
            "executable_count": _count("executable_count"),
            "calendar_only_count": _count("calendar_only_count"),
            "target_mismatch_count": _count("target_mismatch_count"),
            "deleted_count": _count("deleted_count"),
            "failed_count": _count("failed_count"),
            "retryable": bool(payload.get("retryable")),
            "error": str(payload.get("error")) if payload.get("error") else None,
        }
        canonical = json.dumps(
            event, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO intervals_plan_deliveries
                    (fingerprint, source, checkpoint_id, dates_json, status,
                     provider_event_ids_json, desired_count, executable_count,
                     calendar_only_count, target_mismatch_count, deleted_count,
                     failed_count, retryable, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fingerprint,
                    event["source"],
                    event["checkpoint_id"],
                    json.dumps(event["dates"], ensure_ascii=False),
                    event["status"],
                    json.dumps(event["provider_event_ids"], ensure_ascii=False),
                    event["desired_count"],
                    event["executable_count"],
                    event["calendar_only_count"],
                    event["target_mismatch_count"],
                    event["deleted_count"],
                    event["failed_count"],
                    int(event["retryable"]),
                    event["error"],
                ),
            )
            row = conn.execute(
                """SELECT id, fingerprint, source, checkpoint_id, dates_json,
                          status, provider_event_ids_json, desired_count,
                          executable_count, calendar_only_count,
                          target_mismatch_count, deleted_count, failed_count,
                          retryable, error, created_at
                   FROM intervals_plan_deliveries WHERE fingerprint = ?""",
                (fingerprint,),
            ).fetchone()
            conn.commit()
        finally:
            conn.close()
        return self._deserialize_intervals_plan_delivery(row)

    def get_intervals_plan_deliveries(
        self, *, successful_only: bool = False
    ) -> list[dict[str, Any]]:
        """Read immutable plan-delivery events in creation order."""
        conn = self._connect()
        try:
            query = """SELECT id, fingerprint, source, checkpoint_id, dates_json,
                              status, provider_event_ids_json, desired_count,
                              executable_count, calendar_only_count,
                              target_mismatch_count, deleted_count, failed_count,
                              retryable, error, created_at
                       FROM intervals_plan_deliveries"""
            params = ()
            if successful_only:
                query += " WHERE status = ?"
                params = ("success",)
            query += " ORDER BY id"
            rows = conn.execute(query, params).fetchall()
        finally:
            conn.close()
        return [self._deserialize_intervals_plan_delivery(row) for row in rows]

    @staticmethod
    def _deserialize_intervals_plan_delivery(row):
        if not row:
            return None
        try:
            dates = json.loads(row[4])
        except (TypeError, ValueError):
            dates = []
        try:
            provider_event_ids = json.loads(row[6])
        except (TypeError, ValueError):
            provider_event_ids = []
        return {
            "id": row[0],
            "fingerprint": row[1],
            "proposal_id": None,
            "source": row[2],
            "checkpoint_id": row[3],
            "dates": dates if isinstance(dates, list) else [],
            "status": row[5],
            "provider_event_ids": (
                provider_event_ids if isinstance(provider_event_ids, list) else []
            ),
            "desired_count": row[7],
            "executable_count": row[8],
            "calendar_only_count": row[9],
            "target_mismatch_count": row[10],
            "deleted_count": row[11],
            "failed_count": row[12],
            "retryable": bool(row[13]),
            "error": row[14],
            "created_at": row[15],
        }

    def _deserialize_coach_proposal_row(self, row):
        if not row:
            return None

        def _loads(raw):
            if not raw:
                return {}
            try:
                value = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                return {}
            return value if isinstance(value, dict) else {}

        return {
            'id': row[0],
            'date': row[1],
            'action': row[2],
            'status': row[3],
            'params': _loads(row[4]),
            'preview': _loads(row[5]),
            'result': _loads(row[6]),
            'error': row[7],
            'chat_id': row[8],
            'message_id': row[9],
            'resolved_at': row[10],
            'created_at': row[11],
            'source': row[12] if len(row) > 12 else None,
            'source_key': row[13] if len(row) > 13 else None,
            'active_key': row[14] if len(row) > 14 else None,
            'decision_event_id': row[15] if len(row) > 15 else None,
            'base_checkpoint_id': row[16] if len(row) > 16 else None,
            'applied_checkpoint_id': row[17] if len(row) > 17 else None,
            'rollback_checkpoint_id': row[18] if len(row) > 18 else None,
        }

    @backup_write
    def save_coach_constraint(
        self,
        date,
        kind,
        source="coach",
        note=None,
        plan_id=None,
        session_id=None,
        metadata=None,
        sport=None,
        cycle_scope=None,
        cycle_id=None,
    ):
        """Сохраняет durable-ограничение, которое должен учитывать replan.

        ``sport`` задаёт скоуп ограничения (#473): пусто = весь день,
        канонический спорт (bike/run/swim) = только соответствующие ноги дня.
        Свободные формулировки нормализуются алиасами; неизвестный спорт — ValueError.
        """
        allowed_kinds = {
            "sick",
            "unavailable",
            "forced_rest",
            "manual_delete",
            "disabled_plan_day",
        }
        kind = str(kind or "").strip()
        if kind not in allowed_kinds:
            raise ValueError(f"kind must be one of {sorted(allowed_kinds)}")

        # Lazy import keeps data/ free of top-level models/ coupling while sharing
        # the canonical alias map with the planning application layer (#473).
        from models.coach_constraints import normalize_constraint_sport

        normalized_sport = normalize_constraint_sport(sport)

        source = str(source or "coach").strip()
        if not source:
            source = "coach"

        date_value = str(date or "").strip()[:10]
        if not date_value:
            raise ValueError("date must be non-empty")

        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise ValueError("metadata must be a dict")

        scope = cycle_scope or ("athlete" if kind in {"sick", "unavailable", "forced_rest"} and not plan_id and not session_id else "unknown")
        if scope not in {"athlete", "cycle", "unknown"} or (scope != "cycle" and cycle_id is not None):
            raise ValueError("invalid constraint ownership")
        expected = self.planning_write_context() if scope == "cycle" else None
        conn = self._connect()
        if expected is not None:
            from data.planning_cycle_writes import guard_write
            from models.planning_build_confirmation import PlanningBuildPreviewError
            try:
                conn.execute("BEGIN IMMEDIATE")
                current = guard_write(conn, expected)
                if cycle_id is not None and cycle_id != current["cycle_id"]:
                    raise PlanningBuildPreviewError("cycle_not_current", "Ограничение относится к другому циклу.")
                cycle_id = current["cycle_id"]
            except Exception:
                conn.rollback()
                conn.close()
                raise
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO coach_constraints
                (date, kind, status, source, note, plan_id, session_id, metadata_json, sport, cycle_scope, cycle_id)
            VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.clean_value(date_value),
                self.clean_value(kind),
                self.clean_value(source),
                self.clean_value(note),
                self.clean_value(plan_id),
                self.clean_value(session_id),
                json.dumps(metadata, ensure_ascii=False, default=str),
                self.clean_value(normalized_sport),
                scope, cycle_id,
            ),
        )
        constraint_id = cursor.lastrowid
        cursor.execute(
            '''
            SELECT id, date, kind, status, source, note, plan_id, session_id,
                   metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
            FROM coach_constraints
            WHERE id = ?
            ''',
            (constraint_id,),
        )
        row = cursor.fetchone()
        conn.commit()
        conn.close()
        return self._deserialize_coach_constraint_row(row)

    def get_coach_constraint(self, constraint_id):
        """Возвращает одно durable-ограничение по id или None."""
        if constraint_id is None:
            return None
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, date, kind, status, source, note, plan_id, session_id,
                   metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
            FROM coach_constraints
            WHERE id = ?
            LIMIT 1
            ''',
            (int(constraint_id),),
        )
        row = cursor.fetchone()
        conn.close()
        return self._deserialize_coach_constraint_row(row)

    def get_coach_constraints(
        self,
        start_date=None,
        end_date=None,
        active_only=True,
        limit=100,
    ):
        """Возвращает durable-ограничения за окно дат, новые первыми внутри даты."""
        conn = self._connect()
        try:
            return self._get_coach_constraints(conn, start_date, end_date, active_only, limit)
        finally:
            conn.close()

    def _get_coach_constraints(
        self, conn, start_date=None, end_date=None, active_only=True, limit=100,
    ):
        """Read the same bounded constraint view on a caller-owned connection."""
        clauses = []
        params = []
        if start_date:
            clauses.append("date >= ?")
            params.append(str(start_date)[:10])
        if end_date:
            clauses.append("date <= ?")
            params.append(str(end_date)[:10])
        if active_only:
            clauses.append("status = 'active'")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        cursor = conn.cursor()
        cursor.execute(
            f'''
            SELECT id, date, kind, status, source, note, plan_id, session_id,
                   metadata_json, resolved_at, created_at, sport, cycle_scope, cycle_id
            FROM coach_constraints
            {where}
            ORDER BY date ASC, id ASC
            LIMIT ?
            ''',
            (*params, max(1, int(limit or 1))),
        )
        rows = cursor.fetchall()
        return [self._deserialize_coach_constraint_row(row) for row in rows]

    @backup_write
    def deactivate_coach_constraint(self, constraint_id, *, cycle_context=None):
        """Deactivate an owned constraint under the same selected-context lock."""
        from data.planning_cycle_writes import guard_write
        from models.planning_build_confirmation import PlanningBuildPreviewError
        expected = cycle_context or self.planning_write_context(allow_inactive=True)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            current = guard_write(conn, expected, allow_inactive=True)
            row = conn.execute("SELECT cycle_scope,cycle_id FROM coach_constraints WHERE id=?", (int(constraint_id),)).fetchone()
            if row is None:
                return None
            if row[0] != "athlete" and (row[0] != "cycle" or row[1] != current["cycle_id"]):
                raise PlanningBuildPreviewError("constraint_scope_required", "Уточните принадлежность ограничения.")
            resolved = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
            conn.execute("UPDATE coach_constraints SET status='inactive',resolved_at=? WHERE id=?", (resolved, int(constraint_id)))
            row = conn.execute("SELECT id,date,kind,status,source,note,plan_id,session_id,metadata_json,resolved_at,created_at,sport,cycle_scope,cycle_id FROM coach_constraints WHERE id=?", (int(constraint_id),)).fetchone()
            conn.commit()
            return self._deserialize_coach_constraint_row(row)
        finally:
            conn.close()

    def _deserialize_coach_constraint_row(self, row):
        if not row:
            return None
        metadata = {}
        if row[8]:
            try:
                parsed = json.loads(row[8])
                metadata = parsed if isinstance(parsed, dict) else {}
            except (TypeError, json.JSONDecodeError):
                metadata = {}
        return {
            'id': row[0],
            'date': row[1],
            'kind': row[2],
            'status': row[3],
            'source': row[4],
            'note': row[5],
            'plan_id': row[6],
            'session_id': row[7],
            'metadata': metadata,
            'resolved_at': row[9],
            'created_at': row[10],
            'sport': row[11],
            'cycle_scope': row[12] if len(row) > 12 else None,
            'cycle_id': row[13] if len(row) > 13 else None,
        }
    
    def get_activities(self, days=30):
        """Получение активностей из БД"""
        conn = self._connect()
        try:
            return self._get_activities(conn, self._cutoff_date(days))
        finally:
            conn.close()

    def _get_activities(self, conn, cutoff_date):
        """Read the established activity view in the caller's read transaction."""
        query = '''
            SELECT a.*,
                   (
                       SELECT CAST(link.external_id AS TEXT)
                       FROM activity_provider_links AS link
                       WHERE CAST(link.canonical_activity_id AS TEXT) = CAST(a.activity_id AS TEXT)
                         AND link.provider = 'intervals'
                         AND link.external_provider = 'garmin'
                         AND link.external_id IS NOT NULL
                       LIMIT 1
                   ) AS provider_external_id
            FROM activities AS a
            WHERE a.date >= ?
            ORDER BY a.date DESC
        '''
        df = pd.read_sql_query(query, conn, params=(cutoff_date,))
        
        # Преобразование даты в datetime если она есть  
        if not df.empty and 'date' in df.columns:
            # Обрабатываем смешанные форматы дат и нормализуем до полуночи
            df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce').dt.normalize()
        
        return df
    
    def get_hrv_data(self, days=30):
        """Получение данных HRV за последние N дней (исправлено)"""
        from datetime import datetime, timedelta
        conn = self._connect()
        
        # Вычисляем дату начала периода в Python
        start_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
        
        # Используем параметризованный запрос для надежности
        query = """
            SELECT date, rmssd, rmssd_source, stress_score, recovery_score,
                   rmssd_observed_at
            FROM hrv_data
            WHERE date >= ?
            ORDER BY date DESC
        """
        
        try:
            df = pd.read_sql_query(query, conn, params=(start_date,))
        except Exception as e:
            logger.warning(f"Ошибка при выполнении запроса HRV: {e}")
            df = pd.DataFrame() # Возвращаем пустой DataFrame в случае ошибки
        finally:
            conn.close()
        
        # Преобразование даты в datetime, если данные есть
        if not df.empty and 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce')
        
        return df
    
    def save_hrv_data(self, hrv_data):
        """Сохранение HRV данных в БД"""
        conn = self._connect()
        
        for date_str, data in hrv_data.items():
            conn.execute('''
                INSERT OR REPLACE INTO hrv_data 
                (date, rmssd, stress_score, recovery_score)
                VALUES (?, ?, ?, ?)
            ''', (
                self.clean_value(date_str), 
                self.clean_value(data.get('rmssd')), 
                self.clean_value(data.get('stress_score')), 
                self.clean_value(data.get('recovery_score'))
            ))
        
        conn.commit()
        conn.close()
    
    def save_activities(self, activities):
        """Сохранение списка активностей в БД"""
        conn = self._connect()
        columns = ', '.join(self._ACTIVITY_COLUMN_ORDER)
        placeholders = ', '.join('?' for _ in self._ACTIVITY_COLUMN_ORDER)
        
        for activity in activities:
            values = tuple(self.clean_value(activity.get(column)) for column in self._ACTIVITY_COLUMN_ORDER)
            conn.execute(
                f'''
                INSERT OR REPLACE INTO activities ({columns})
                VALUES ({placeholders})
                ''',
                values,
            )
        
        conn.commit()
        conn.close()

    def get_activity(self, activity_id):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_activity(activity_id)
        finally:
            conn.close()

    def get_activity_tags(self, activity_id):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_activity_tags(activity_id)
        finally:
            conn.close()

    def add_activity_tag(self, activity_id, tag):
        conn = self._connect()
        try:
            ActivityStore(conn, self.clean_value).add_activity_tag(activity_id, tag)
            conn.commit()
        finally:
            conn.close()

    def remove_activity_tag(self, activity_id, tag):
        conn = self._connect()
        try:
            ActivityStore(conn, self.clean_value).remove_activity_tag(activity_id, tag)
            conn.commit()
        finally:
            conn.close()

    def get_all_activity_tags(self):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_all_activity_tags()
        finally:
            conn.close()

    def get_activity_coach_notes(self, activity_id):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_activity_coach_notes(
                activity_id
            )
        finally:
            conn.close()

    def save_activity_coach_notes(self, activity_id, body, source="coach"):
        conn = self._connect()
        try:
            ActivityStore(conn, self.clean_value).save_activity_coach_notes(
                activity_id, body, source=source
            )
            conn.commit()
        finally:
            conn.close()

    def get_all_activity_coach_notes(self):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_all_activity_coach_notes()
        finally:
            conn.close()

    def save_activity_intervals(self, activity_id, intervals):
        conn = self._connect()
        try:
            ActivityStore(conn, self.clean_value).save_activity_intervals(
                activity_id, intervals
            )
            conn.commit()
        finally:
            conn.close()

    def get_activity_intervals(self, activity_id):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_activity_intervals(
                activity_id
            )
        finally:
            conn.close()

    def get_activity_interval_retries(self):
        conn = self._connect()
        try:
            return ActivityStore(
                conn, self.clean_value
            ).get_activity_interval_retries()
        finally:
            conn.close()

    def save_activity_power_curve(self, activity_id, curve):
        conn = self._connect()
        try:
            ActivityStore(conn, self.clean_value).save_activity_power_curve(
                activity_id, curve
            )
            conn.commit()
        finally:
            conn.close()

    def get_activity_power_curve(self, activity_id):
        conn = self._connect()
        try:
            return ActivityStore(conn, self.clean_value).get_activity_power_curve(
                activity_id
            )
        finally:
            conn.close()

    def get_intervals_provider_activity_id(self, canonical_activity_id):
        conn = self._connect()
        try:
            return ActivityStore(
                conn, self.clean_value
            ).get_intervals_provider_activity_id(canonical_activity_id)
        finally:
            conn.close()

    def clean_test_data(self):
        """Очистка всех тестовых данных из базы"""
        conn = self._connect()
        cursor = conn.cursor()
        
        # Удаляем тестовые активности
        test_patterns = ['test_%', 'date_test_%', 'test_df_%']
        total_deleted = 0
        
        for pattern in test_patterns:
            cursor.execute('DELETE FROM activities WHERE activity_id LIKE ?', (pattern,))
            total_deleted += cursor.rowcount
        
        # Удаляем дубликаты активностей
        cursor.execute('''
            DELETE FROM activities 
            WHERE rowid NOT IN (
                SELECT MAX(rowid) 
                FROM activities 
                GROUP BY activity_id
            )
        ''')
        duplicates_deleted = cursor.rowcount
        
        conn.commit()
        conn.close()
        
        return {
            'test_activities_deleted': total_deleted,
            'duplicates_deleted': duplicates_deleted
        }
    
    def get_latest_data_dates(self):
        """Последние даты (YYYY-MM-DD) по таблицам синка для инкрементального режима"""
        conn = self._connect()
        cursor = conn.cursor()

        latest = {}
        for table in ('activities', 'hrv_data', 'sleep_data', 'daily_health'):
            try:
                cursor.execute(f'SELECT MAX(substr(date, 1, 10)) FROM {table}')
                row = cursor.fetchone()
                latest[table] = row[0] if row and row[0] else None
            except sqlite3.OperationalError:
                latest[table] = None

        conn.close()
        return latest

    def get_sync_cursor(self, provider, domain):
        """M1 (#270): read the persistent per-provider/per-domain sync cursor — the ISO
        high-water boundary of the last fully-processed window — or None if unset."""
        conn = self._connect()
        try:
            cursor = conn.cursor()
            cursor.execute(
                'SELECT cursor_value FROM sync_cursors WHERE provider=? AND domain=?',
                (provider, domain),
            )
            row = cursor.fetchone()
        finally:
            conn.close()
        return row[0] if row and row[0] else None

    def set_sync_cursor(self, provider, domain, cursor_value):
        """M1 (#270): upsert the sync cursor MONOTONICALLY — never lower an existing
        high-water boundary. A historical reload (explicit ``days=N``, bootstrap replay)
        processes old windows but must not pull the cursor backward (§4).

        Only a valid calendar date is accepted (via :func:`_parse_cursor_date`), stored
        NORMALIZED as ``YYYY-MM-DD``; a non-date value raises ``ValueError`` at this
        boundary rather than being persisted (review P1 — else lexicographic max could
        pin a garbage value and re-bootstrap forever). Monotonicity compares parsed
        dates, so a corrupt PERSISTED value is likewise surfaced, not silently maxed.
        Returns the stored (possibly unchanged) ISO-date string."""
        new_date = parse_cursor_date(cursor_value)
        conn = self._connect()
        try:
            cursor = conn.cursor()
            cursor.execute(
                'SELECT cursor_value FROM sync_cursors WHERE provider=? AND domain=?',
                (provider, domain),
            )
            row = cursor.fetchone()
            if row is None:
                effective = new_date
                cursor.execute(
                    'INSERT INTO sync_cursors (provider, domain, cursor_value, updated_at) '
                    'VALUES (?, ?, ?, CURRENT_TIMESTAMP)',
                    (provider, domain, effective.isoformat()),
                )
            else:
                existing_date = parse_cursor_date(row[0])
                effective = max(existing_date, new_date)
                if effective != existing_date:
                    cursor.execute(
                        'UPDATE sync_cursors SET cursor_value=?, updated_at=CURRENT_TIMESTAMP '
                        'WHERE provider=? AND domain=?',
                        (effective.isoformat(), provider, domain),
                    )
            conn.commit()
        finally:
            conn.close()
        return effective.isoformat()

    def get_subjective_wellness(self, as_of: str) -> dict[str, Any] | None:
        """Return latest Intervals observation on/before the provider-local day."""
        day = parse_cursor_date(as_of).isoformat()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT date, payload_json, received_at FROM subjective_wellness "
                "WHERE provider='intervals' AND date<=? ORDER BY date DESC LIMIT 1", (day,),
            ).fetchone()
            return None if row is None else {
                "date": row[0], "observation": json.loads(row[1]), "received_at": row[2],
            }
        finally:
            conn.close()

    def sync_wellness_batch(
        self,
        records,
        *,
        provider,
        cursor_value,
        primary_source=None,
        received_at=None,
    ):
        """Atomically project one provider wellness chunk and its cursor.

        Recovery provenance is metric-scoped: each overlapping metric follows
        ``primary_source`` while provider-only fields (for example Garmin sleep
        stages) are preserved.  The cursor is committed in the same SQLite
        transaction, so no clean boundary can get ahead of partially written
        recovery data.
        """
        provider = str(provider or "").strip().lower()
        primary_source = str(
            primary_source or Settings.PRIMARY_WELLNESS_SOURCE
        ).strip().lower()
        supported = {"garmin", "intervals"}
        if provider not in supported or primary_source not in supported:
            raise ValueError("wellness provider and primary_source must be garmin/intervals")
        boundary = parse_cursor_date(cursor_value)
        counts = {
            "hrv_new": 0,
            "hrv_updated": 0,
            "sleep_new": 0,
            "sleep_updated": 0,
            "health_new": 0,
            "health_updated": 0,
            "skipped": 0,
            "subjective_new": 0,
            "subjective_updated": 0,
        }

        def should_replace(current, current_source, current_provider=None):
            if current is None:
                return True
            source = str(current_provider or current_source or "legacy_unknown")
            return (
                source == provider
                or provider == primary_source
                or source not in supported
            )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            for record in records or []:
                day = parse_cursor_date(record.get("date")).isoformat()
                touched = False

                hrv = record.get("hrv") or {}
                if hrv:
                    row = cursor.execute(
                        "SELECT rmssd, rmssd_source FROM hrv_data WHERE date=?",
                        (day,),
                    ).fetchone()
                    incoming = self.clean_value(hrv.get("rmssd"))
                    if row is None:
                        cursor.execute(
                            "INSERT INTO hrv_data(date, rmssd, rmssd_source, "
                            "rmssd_observed_at) VALUES (?, ?, ?, ?)",
                            (day, incoming, provider, day),
                        )
                        counts["hrv_new"] += 1
                    elif should_replace(row[0], row[1]):
                        # Provider-local `id` is the observation date (issue #557).
                        cursor.execute(
                            "UPDATE hrv_data SET rmssd=?, rmssd_source=?, "
                            "rmssd_observed_at=? WHERE date=?",
                            (incoming, provider, day, day),
                        )
                        counts["hrv_updated"] += 1
                    touched = True

                sleep = record.get("sleep") or {}
                if sleep:
                    row = cursor.execute(
                        "SELECT total_sleep_minutes, total_sleep_source, sleep_score, "
                        "sleep_score_source FROM sleep_data WHERE date=?",
                        (day,),
                    ).fetchone()
                    if row is None:
                        columns = ["date"]
                        values = [day]
                        for column in (
                            "total_sleep_minutes",
                            "sleep_score",
                            "deep_sleep_minutes",
                            "light_sleep_minutes",
                            "rem_sleep_minutes",
                            "awakenings_count",
                            "bedtime",
                            "wakeup_time",
                            "sleep_efficiency",
                            "awake_sleep_minutes",
                        ):
                            if column in sleep:
                                columns.append(column)
                                values.append(self.clean_value(sleep.get(column)))
                        if "total_sleep_minutes" in sleep:
                            columns.append("total_sleep_source")
                            values.append(provider)
                            # The provider-local `id` IS the observation date.
                            columns.append("total_sleep_observed_at")
                            values.append(day)
                        if "sleep_score" in sleep:
                            columns.append("sleep_score_source")
                            values.append(provider)
                            columns.append("sleep_score_observed_at")
                            values.append(day)
                        placeholders = ", ".join("?" for _ in columns)
                        cursor.execute(
                            f"INSERT INTO sleep_data ({', '.join(columns)}) "
                            f"VALUES ({placeholders})",
                            values,
                        )
                        counts["sleep_new"] += 1
                    else:
                        updates = {}
                        if (
                            "total_sleep_minutes" in sleep
                            and should_replace(row[0], row[1])
                        ):
                            updates["total_sleep_minutes"] = self.clean_value(
                                sleep.get("total_sleep_minutes")
                            )
                            updates["total_sleep_source"] = provider
                            updates["total_sleep_observed_at"] = day
                        score_provider = (
                            row[1] if row[1] in supported else row[3]
                        )
                        if "sleep_score" in sleep and should_replace(
                            row[2],
                            row[3],
                            score_provider,
                        ):
                            updates["sleep_score"] = self.clean_value(sleep.get("sleep_score"))
                            updates["sleep_score_source"] = provider
                            updates["sleep_score_observed_at"] = day
                        for column in (
                            "deep_sleep_minutes",
                            "light_sleep_minutes",
                            "rem_sleep_minutes",
                            "awakenings_count",
                            "bedtime",
                            "wakeup_time",
                            "sleep_efficiency",
                            "awake_sleep_minutes",
                        ):
                            if column in sleep and sleep.get(column) is not None:
                                updates[column] = self.clean_value(sleep.get(column))
                        if updates:
                            clause = ", ".join(f"{column}=?" for column in updates)
                            cursor.execute(
                                f"UPDATE sleep_data SET {clause} WHERE date=?",
                                [*updates.values(), day],
                            )
                            counts["sleep_updated"] += 1
                    touched = True

                health = record.get("health") or {}
                if health:
                    row = cursor.execute(
                        "SELECT resting_hr, resting_hr_source, steps, steps_source "
                        "FROM daily_health WHERE date=?",
                        (day,),
                    ).fetchone()
                    metrics = (
                        ("resting_hr", "resting_hr_source", 0, 1),
                        ("steps", "steps_source", 2, 3),
                    )
                    # Provider-local `id` is the observation date of every metric
                    # accepted from this wellness record (issue #557).
                    provenance_columns = {"resting_hr": "resting_hr_observed_at"}
                    if row is None:
                        columns = ["date"]
                        values = [day]
                        for metric, source_column, _, _ in metrics:
                            if metric in health:
                                columns.extend((metric, source_column))
                                values.extend(
                                    (self.clean_value(health.get(metric)), provider)
                                )
                                provenance = provenance_columns.get(metric)
                                if provenance:
                                    columns.append(provenance)
                                    values.append(day)
                        if len(columns) > 1:
                            placeholders = ", ".join("?" for _ in columns)
                            cursor.execute(
                                f"INSERT INTO daily_health ({', '.join(columns)}) "
                                f"VALUES ({placeholders})",
                                values,
                            )
                            counts["health_new"] += 1
                    else:
                        updates = {}
                        for metric, source_column, value_index, source_index in metrics:
                            if metric in health and should_replace(
                                row[value_index], row[source_index]
                            ):
                                updates[metric] = self.clean_value(health.get(metric))
                                updates[source_column] = provider
                                provenance = provenance_columns.get(metric)
                                if provenance:
                                    updates[provenance] = day
                        if updates:
                            clause = ", ".join(
                                f"{column}=?" for column in updates
                            )
                            cursor.execute(
                                f"UPDATE daily_health SET {clause} WHERE date=?",
                                [*updates.values(), day],
                            )
                            counts["health_updated"] += 1
                    touched = True

                if provider == "intervals" and record.get("subjective"):
                    stamp = utc_timestamp(received_at)
                    if stamp is None:
                        raise ValueError("subjective wellness requires aware fetch timestamp")
                    change = save_subjective_wellness(
                        cursor, day, record["subjective"], stamp,
                    )
                    if change:
                        counts[f"subjective_{change}"] += 1
                    touched = True

                if not touched:
                    counts["skipped"] += 1

            existing = cursor.execute(
                "SELECT cursor_value FROM sync_cursors WHERE provider=? AND domain='wellness'",
                (provider,),
            ).fetchone()
            effective = boundary
            if existing and existing[0]:
                effective = max(parse_cursor_date(existing[0]), boundary)
            cursor.execute(
                """
                INSERT INTO sync_cursors(provider, domain, cursor_value, updated_at)
                VALUES (?, 'wellness', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(provider, domain) DO UPDATE SET
                    cursor_value=excluded.cursor_value,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (provider, effective.isoformat()),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        counts["changes"] = sum(
            value for key, value in counts.items() if key.endswith(("_new", "_updated"))
        )
        counts["cursor_value"] = effective.isoformat()
        return counts


    def _resolve_garmin_coordinate(self, cursor, garmin_id):
        """Assign ``canonical_activity_id`` + ``match_status`` for every link that
        shares the Garmin coordinate ``(garmin, garmin_id)``, order-independently.

        A Garmin coordinate is the only mergeable namespace in the beta: the Garmin
        self-link (``provider_activity_id == garmin_id``) plus any Intervals links
        that reference it. Rules (ADR-0008 п.2):
        - exactly one Intervals claimant + a Garmin link → unique match → both on
          ``garmin_id``, ``matched``;
        - exactly one Intervals claimant, no Garmin link → standalone, ``unmatched``
          (pending the Garmin activity);
        - two+ Intervals claimants → ambiguous: NONE merges — every one goes to its
          own ``intervals_<id>`` canonical and is flagged ``ambiguous`` (so no
          arbitrary first-arrival winner).

        Returns the set of canonical ids touched (old + new), for reprojection.
        """
        # The Garmin activity is identified by its provider_activity_id (the Garmin id
        # IS the coordinate), NOT by a self-referential external_id — so a BACKFILLED
        # Garmin self-link (external_id NULL, ADR-0008 п.7) is still found and merges
        # with its Intervals copy. Intervals copies reference it via the external
        # coordinate (garmin, id). An OR returns each row once, so no dedup is needed.
        cursor.execute(
            "SELECT id, provider, provider_activity_id, canonical_activity_id "
            "FROM activity_provider_links "
            "WHERE (provider='garmin' AND provider_activity_id=?) "
            "   OR (external_provider='garmin' AND external_id=?)",
            (garmin_id, garmin_id),
        )
        links = cursor.fetchall()
        touched = {row[3] for row in links}  # current canonicals, before reassignment
        garmin_links = [row for row in links if row[1] == 'garmin']
        intervals_links = [row for row in links if row[1] == 'intervals']

        def assign(link_id, canonical, status):
            cursor.execute(
                'UPDATE activity_provider_links SET canonical_activity_id=?, match_status=? WHERE id=?',
                (canonical, status, link_id),
            )
            touched.add(canonical)

        if len(intervals_links) >= 2:
            for row in intervals_links:
                assign(row[0], f"intervals_{row[2]}", 'ambiguous')
            for row in garmin_links:
                assign(row[0], garmin_id, 'unmatched')
        elif len(intervals_links) == 1:
            interval = intervals_links[0]
            if garmin_links:
                assign(interval[0], garmin_id, 'matched')
                for row in garmin_links:
                    assign(row[0], garmin_id, 'matched')
            else:
                assign(interval[0], f"intervals_{interval[2]}", 'unmatched')
        else:
            for row in garmin_links:
                assign(row[0], garmin_id, 'unmatched')

        return touched

    def _project_canonical(self, cursor, canonical_id, primary_source):
        """Rebuild the ``activities`` row for ``canonical_id`` from the payloads of
        its provider-links (ADR-0008 п.4). The primary source's payload wins; absent
        it, the alphabetically-first provider's payload (deterministic). A canonical
        with no links is deleted; one whose links carry no payload is left untouched.
        This is what makes merges, demotions and identity changes lossless and
        order-independent — canonical fields are always a pure function of the links.
        """
        cursor.execute(
            'SELECT provider, provider_payload FROM activity_provider_links '
            'WHERE canonical_activity_id=?',
            (canonical_id,),
        )
        rows = cursor.fetchall()
        if not rows:
            cursor.execute('DELETE FROM activities WHERE activity_id=?', (canonical_id,))
            return
        selected_id = activity_manual_links.preferred_intervals_id(cursor.connection, canonical_id)
        if selected_id:
            selected = cursor.execute(
                "SELECT provider_payload FROM activity_provider_links "
                "WHERE provider='intervals' AND provider_activity_id=?", (selected_id,),
            ).fetchone()
            if not selected or not selected[0]:
                raise ValueError('manual activity link has no selected payload')
            rows = [('intervals', selected[0])]
            primary_source = 'intervals'
        payloads = {}
        for provider, payload_json in rows:
            if payload_json:
                try:
                    payloads[provider] = json.loads(payload_json)
                except (TypeError, ValueError):
                    continue
        if not payloads:
            return  # e.g. legacy links without a snapshot — keep the existing row
        chosen = payloads.get(primary_source) or payloads[min(payloads)]
        row = {**chosen, 'activity_id': canonical_id}
        columns = self._ACTIVITY_COLUMN_ORDER
        # Create-or-update rather than INSERT OR REPLACE: REPLACE deletes+reinserts
        # and re-stamps the `created_at` default, so a repeat projection of identical
        # data would churn created_at. An UPDATE of the projected columns leaves
        # created_at untouched (idempotent).
        cursor.execute('SELECT 1 FROM activities WHERE activity_id=?', (canonical_id,))
        if cursor.fetchone() is None:
            values = tuple(self.clean_value(row.get(column)) for column in columns)
            cursor.execute(
                f"INSERT INTO activities ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
        else:
            update_columns = [column for column in columns if column != 'activity_id']
            set_sql = ', '.join(f"{column}=?" for column in update_columns)
            values = [self.clean_value(row.get(column)) for column in update_columns]
            values.append(canonical_id)
            cursor.execute(f"UPDATE activities SET {set_sql} WHERE activity_id=?", tuple(values))

    def write_provider_activity(self, canonical, link, *, primary_source):
        """ADR-0008 (#269): atomically write ONE provider activity — provider-link
        (with its field snapshot) + a re-projected canonical row — in a SINGLE
        transaction. Does NOT advance any sync cursor: cursor advance is a
        batch-level step (see ``services.activity_ingest.ingest_provider_batch``),
        never inside a per-activity transaction.

        The link stores the source's normalized fields (``provider_payload``); the
        canonical ``activities`` row is then a deterministic PROJECTION of the links
        (:meth:`_project_canonical`). Canonical assignment for a Garmin coordinate is
        resolved order-independently by :meth:`_resolve_garmin_coordinate`. Together
        these make every event — first ingest, cross-provider merge, ambiguous
        duplicate, external-identity change — lossless and independent of arrival
        order, and guarantee no link is ever left without its canonical.

        ``link`` carries ``provider``, ``provider_activity_id``,
        ``external_provider``, ``external_id``, ``provider_tss`` and a
        ``standalone_canonical_id``. ``primary_source`` decides which provider's
        payload is authoritative for the canonical row; the data layer stays
        config-agnostic and receives the resolved value.
        """
        provider = link.get('provider')
        provider_activity_id = self.clean_value(link.get('provider_activity_id'))
        if not provider or not provider_activity_id:
            raise ValueError(
                "write_provider_activity: link requires provider and provider_activity_id"
            )
        standalone_id = (
            self.clean_value(link.get('standalone_canonical_id'))
            or self.clean_value(canonical.get('activity_id'))
        )
        if not standalone_id:
            raise ValueError("write_provider_activity: a canonical/standalone id is required")
        external_provider = self.clean_value(link.get('external_provider'))
        external_id = self.clean_value(link.get('external_id'))
        provider_tss = self.clean_value(link.get('provider_tss'))
        payload_json = json.dumps(canonical, default=str)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()

            # Existing link → re-ingest idempotency + external-identity-change detection.
            cursor.execute(
                'SELECT id, canonical_activity_id, external_provider, external_id, provider_payload '
                'FROM activity_provider_links WHERE provider=? AND provider_activity_id=?',
                (provider, provider_activity_id),
            )
            existing_link = cursor.fetchone()
            affected = set()
            old_garmin_coord = None
            if existing_link:
                affected.add(existing_link[1])
                if existing_link[2] == 'garmin':
                    old_garmin_coord = existing_link[3]
                same_garmin_source = provider == 'garmin' or (
                    provider == 'intervals' and external_provider == existing_link[2] == 'garmin'
                    and external_id == existing_link[3]
                )
                if same_garmin_source and existing_link[4]:
                    try:
                        previous = json.loads(existing_link[4])
                    except (TypeError, ValueError):
                        previous = None
                    if (isinstance(previous, dict) and previous.get('date') == canonical.get('date')
                            and 'garmin_swim_workout_id' in previous):
                        payload_json = json.dumps({
                            **canonical,
                            'garmin_swim_workout_id': previous['garmin_swim_workout_id'],
                        }, default=str)
                cursor.execute(
                    '''UPDATE activity_provider_links
                       SET canonical_activity_id=?, external_provider=?, external_id=?,
                           provider_tss=?, provider_payload=?, match_status='unmatched'
                       WHERE id=?''',
                    (standalone_id, external_provider, external_id, provider_tss,
                     payload_json, existing_link[0]),
                )
            else:
                cursor.execute(
                    '''INSERT INTO activity_provider_links
                         (canonical_activity_id, provider, provider_activity_id,
                          external_provider, external_id, provider_tss, provider_payload,
                          match_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'unmatched')''',
                    (standalone_id, provider, provider_activity_id,
                     external_provider, external_id, provider_tss, payload_json),
                )
            affected.add(standalone_id)

            # Resolve canonical assignment for the affected Garmin coordinate(s): the
            # new one, and the old one too if the coordinate changed.
            new_garmin_coord = external_id if external_provider == 'garmin' else None
            if new_garmin_coord:
                affected |= self._resolve_garmin_coordinate(cursor, new_garmin_coord)
            if old_garmin_coord and old_garmin_coord != new_garmin_coord:
                affected |= self._resolve_garmin_coordinate(cursor, old_garmin_coord)

            affected = activity_manual_links.enforce(cursor, affected)

            # The link's canonical assignment and match_status are final once the
            # coordinate is resolved above — projection only rewrites `activities`,
            # never the links — so read them BEFORE projecting.
            cursor.execute(
                'SELECT canonical_activity_id, match_status FROM activity_provider_links '
                'WHERE provider=? AND provider_activity_id=?',
                (provider, provider_activity_id),
            )
            final = cursor.fetchone()

            # canonical_created (M1 D1): will this activity's RESOLVED canonical row be
            # CREATED by the projection below, or does it already exist? Measured by
            # activities-row existence, NOT link existence — matching the legacy
            # `sync_activities` new/updated semantics. So a Garmin activity resolved
            # onto a pre-existing legacy row (no prior link) counts as `updated`, while
            # a Garmin activity that supersedes a standalone `intervals_<id>` gets a
            # brand-new canonical and counts as `new`. Re-added additively for the
            # Garmin sync counters (ADR-0008 п.5; removed in M0 round 3).
            cursor.execute('SELECT 1 FROM activities WHERE activity_id=?', (final[0],))
            canonical_created = cursor.fetchone() is None

            # Re-project every touched canonical from its links (lossless & ordered).
            for canonical_id in affected:
                self._project_canonical(cursor, canonical_id, primary_source)

            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return {
            'canonical_activity_id': final[0],
            'provider': provider,
            'match_status': final[1],
            'ambiguous': final[1] == 'ambiguous',
            'canonical_created': canonical_created,
        }

    def backfill_activity_provider_links(self, classify, *, primary_source='garmin'):
        """ADR-0008 п.7 (#269): offline, idempotent backfill — one provider-link per
        existing canonical activity, classified by ``classify(activity_id)`` (the
        service owns the policy; the data layer stays policy-free). Never touches
        the network; ``external_id`` stays NULL (a later ingest attaches the
        cross-provider link when Intervals data arrives). ``provider_tss`` ← current
        ``source_tss``. Existing Intervals claimants are resolved and every touched
        canonical is projected in this SAME transaction, so the repair cannot leave
        an inserted Garmin link beside a duplicate canonical after failure.
        Re-running inserts nothing new and mutates no classification.
        """
        if primary_source not in {'garmin', 'intervals'}:
            raise ValueError("primary_source must be 'garmin' or 'intervals'")
        columns = self._ACTIVITY_COLUMN_ORDER
        conn = self._connect()
        try:
            cursor = conn.cursor()
            cursor.execute(f"SELECT {', '.join(columns)} FROM activities")
            activity_rows = cursor.fetchall()
            # An activity already COVERED by any provider-link (its id is some link's
            # canonical_activity_id) must be skipped — including projection-created
            # canonicals like `intervals_<id>`, which would otherwise be misclassified
            # as `legacy_unknown` and get a spurious second link. Backfill is only for
            # legacy activities that predate the provider-link model.
            cursor.execute('SELECT canonical_activity_id FROM activity_provider_links')
            # Real pre-migration DBs can have INTEGER activities.activity_id while
            # provider links are TEXT. Normalize both sides or a covered numeric row
            # compares unequal and the UNIQUE(provider, provider_activity_id) insert
            # rolls back the entire repair.
            covered = {str(row[0]) for row in cursor.fetchall()}

            counts = {'garmin': 0, 'demo': 0, 'legacy_unknown': 0, 'skipped_existing': 0}
            for values in activity_rows:
                record = dict(zip(columns, values))
                activity_id = record.get('activity_id')
                if activity_id is None or str(activity_id).strip() == '':
                    continue
                activity_id_text = str(activity_id).strip()
                if activity_id_text in covered:
                    counts['skipped_existing'] += 1
                    continue
                provider = classify(activity_id_text)
                # Snapshot the existing canonical fields onto the link so the link is
                # self-describing (projection stays lossless if the row is later
                # re-derived from the link set).
                payload_json = json.dumps(record, default=str)
                cursor.execute(
                    '''INSERT INTO activity_provider_links
                         (canonical_activity_id, provider, provider_activity_id,
                          external_provider, external_id, provider_tss, provider_payload,
                          match_status)
                       VALUES (?, ?, ?, NULL, NULL, ?, ?, 'unmatched')''',
                    (activity_id_text, provider, activity_id_text,
                     self.clean_value(record.get('source_tss')), payload_json),
                )
                covered.add(activity_id_text)
                counts[provider] = counts.get(provider, 0) + 1

                affected = {activity_id_text}
                if provider == 'garmin':
                    affected |= self._resolve_garmin_coordinate(
                        cursor,
                        activity_id_text,
                    )
                for canonical_id in sorted(affected):
                    self._project_canonical(cursor, canonical_id, primary_source)

            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return counts

    def sync_hrv_data(self, hrv_data):
        """Умная синхронизация HRV данных без дублей"""
        if not hrv_data:
            return {'new': 0, 'updated': 0}
        
        conn = self._connect()
        cursor = conn.cursor()
        
        # Получаем существующие даты
        cursor.execute(
            'SELECT date, rmssd, rmssd_source, rmssd_observed_at FROM hrv_data'
        )
        existing = {row[0]: (row[1], row[2], row[3]) for row in cursor.fetchall()}
        
        new_count = 0
        updated_count = 0
        
        for date_str, data in hrv_data.items():
            clean_date = self.clean_value(date_str)
            
            incoming_source = self.clean_value(
                data.get('rmssd_source') or 'legacy_unknown'
            )
            if clean_date in existing:
                current_rmssd, current_source, _current_observed = existing[clean_date]
                replace_rmssd = (
                    current_rmssd is None
                    or current_source == incoming_source
                    or incoming_source == Settings.PRIMARY_WELLNESS_SOURCE
                    or current_source not in {'garmin', 'intervals'}
                )
                updates = {
                    'stress_score': self.clean_value(data.get('stress_score')),
                    'recovery_score': self.clean_value(data.get('recovery_score')),
                }
                if replace_rmssd and 'rmssd' in data:
                    incoming_rmssd = self.clean_value(data.get('rmssd'))
                    updates['rmssd'] = incoming_rmssd
                    updates['rmssd_source'] = incoming_source
                    # Provenance следует за значением: дата сохраняется только
                    # при неизменном значении, иначе очищается (issue #557).
                    write_observed, resolved = self._observation_provenance_update(
                        incoming_observed=data.get('rmssd_observed_at'),
                        incoming_value=incoming_rmssd,
                        stored_value=current_rmssd,
                    )
                    if write_observed:
                        updates['rmssd_observed_at'] = self.clean_value(resolved)
                clause = ', '.join(f"{column}=?" for column in updates)
                cursor.execute(
                    f'UPDATE hrv_data SET {clause} WHERE date=?',
                    [*updates.values(), clean_date],
                )
                updated_count += 1
            else:
                # Вставляем новую запись
                cursor.execute('''
                    INSERT INTO hrv_data
                        (date, rmssd, rmssd_source, stress_score, recovery_score,
                         rmssd_observed_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (
                    clean_date,
                    self.clean_value(data.get('rmssd')),
                    incoming_source,
                    self.clean_value(data.get('stress_score')),
                    self.clean_value(data.get('recovery_score')),
                    self.clean_value(data.get('rmssd_observed_at'))
                ))
                existing[clean_date] = (
                    self.clean_value(data.get('rmssd')),
                    incoming_source,
                    self.clean_value(data.get('rmssd_observed_at')),
                )
                new_count += 1
        
        conn.commit()
        conn.close()
        
        return {
            'new': new_count,
            'updated': updated_count
        }
    
    def clear_all_data(self):
        """Очистка всех данных из базы"""
        conn = self._connect()
        try:
            from services.snapshot_runtime import prepare_reset
            conn.execute('BEGIN IMMEDIATE')
            protected_reset = prepare_reset(self)
            self._clear_all_data(conn)
            # RAISE(IGNORE) может пропустить DELETE без исключения.
            if conn.execute(
                "SELECT EXISTS(SELECT 1 FROM run_prescription_versions) "
                "OR EXISTS(SELECT 1 FROM run_prescription_previews)"
            ).fetchone()[0]:
                raise sqlite3.IntegrityError("Incomplete run prescription reset")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        # Business reset is committed; a failed copy warns, never replays DELETE.
        if protected_reset:
            from services.snapshot_runtime import backup_operation
            with backup_operation(self, 'post_reset', changed=True):
                pass

    def _clear_all_data(self, conn: sqlite3.Connection) -> None:
        """Очистка в одной транзакции; ошибки не оставляют снятый выбор цикла."""
        cursor = conn.cursor()

        cursor.execute('DELETE FROM planning_build_previews')
        cursor.execute('DELETE FROM swim_calendar_previews')
        cursor.execute('DELETE FROM swim_delivery_previews')
        cursor.execute('DELETE FROM garmin_swim_delivery_previews')
        cursor.execute('DELETE FROM swim_import_reparses')
        cursor.execute('DELETE FROM swim_import_previews')
        cursor.execute('DELETE FROM swim_import_revisions')
        cursor.execute('DELETE FROM swim_import_sources')
        cursor.execute('DELETE FROM swim_program_previews')
        cursor.execute('DELETE FROM swim_program_versions')
        cursor.execute('DELETE FROM run_prescription_versions')
        cursor.execute('DELETE FROM run_prescription_previews')
        cursor.execute('DELETE FROM swim_exercise_versions')
        reset_cycle_store(conn)
        
        # Очищаем все таблицы
        cursor.execute('DELETE FROM activities')
        cursor.execute('DELETE FROM hrv_data') 
        cursor.execute('DELETE FROM user_settings')
        
        # Очищаем новые таблицы
        try:
            cursor.execute('DELETE FROM sleep_data')
        except sqlite3.OperationalError:
            pass
            
        try:
            cursor.execute('DELETE FROM daily_health')
        except sqlite3.OperationalError:
            pass
            
        try:
            cursor.execute('DELETE FROM training_status')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM planning_checkpoints')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM coach_decisions')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM coach_proposals')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM recovery_decisions')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM recovery_evidence_heads')
        except sqlite3.OperationalError:
            pass

        try:
            cursor.execute('DELETE FROM session_quality_predictions')
        except sqlite3.OperationalError:
            pass

        for table in (
            'subjective_wellness',
            'session_feedback',
            'athlete_feedback_facts',
            'session_feedback_prompt_events',
            'session_quality_evaluations',
            'readiness_snapshots',
            'recovery_episodes',
            'athlete_profile',
            # #887: ручные пороги — часть пользовательских данных, сброс чистит журнал.
            'manual_threshold_events',
            # ADR-0008 (#269): provider-links must be cleared with activities, else
            # a reset leaves orphan links that double-count load on the next sync.
            'activity_provider_links',
            'activity_manual_links',
            # M1 (#270): sync cursors must be cleared too, else a reset wipes the
            # activities but leaves a high-water boundary and the purged history never
            # re-syncs (next sync starts after an already-deleted date). Cleared →
            # next sync bootstraps the 90-day window (M1-T8).
            'sync_cursors',
        ):
            try:
                cursor.execute(f'DELETE FROM {table}')
            except sqlite3.OperationalError:
                pass

        try:
            cursor.execute('DELETE FROM coach_constraints')
        except sqlite3.OperationalError:
            pass
        
    def get_user_setting(self, key, default=None):
        """Получение пользовательской настройки по ключу."""
        conn = self._connect()
        cursor = conn.cursor()
        cursor.execute('SELECT value FROM user_settings WHERE key = ?', (key,))
        row = cursor.fetchone()
        conn.close()
        if row is None:
            return default
        return row[0]

    def set_user_setting(self, key, value):
        """Сохранение пользовательской настройки."""
        conn = self._connect()
        conn.execute(
            '''
            INSERT INTO user_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            ''',
            (key, value),
        )
        conn.commit()
        conn.close()

    def delete_user_setting(self, key):
        """Удаление пользовательской настройки."""
        conn = self._connect()
        conn.execute('DELETE FROM user_settings WHERE key = ?', (key,))
        conn.commit()
        conn.close()

    def save_athlete_profile(self, profile):
        """Сохраняет новый append-only снэпшот athlete profile."""
        conn = self._connect()
        try:
            AthleteProfileStore(conn, self.clean_value).save(profile)
            conn.commit()
        finally:
            conn.close()

    def get_athlete_profile(self):
        """Возвращает самый свежий снэпшот athlete profile, или None если ещё ничего не синкалось."""
        conn = self._connect()
        try:
            return self._get_athlete_profile(conn)
        finally:
            conn.close()

    def _get_athlete_profile(self, conn):
        """Read profile on an existing transaction, preserving public semantics."""
        return AthleteProfileStore(conn, self.clean_value).get()

    # --- #887 manual threshold journal (thin facades over the store) ---

    def record_manual_threshold(self, field, discipline, value):
        """Append a set event unless the active manual value already matches."""
        conn = self._connect()
        try:
            inserted = ThresholdOverrideStore(conn).record_set(
                field, discipline, value
            )
            conn.commit()
            return inserted
        finally:
            conn.close()

    def reset_manual_threshold(self, field, discipline):
        """Append a reset event unless no manual value is active."""
        conn = self._connect()
        try:
            inserted = ThresholdOverrideStore(conn).record_reset(field, discipline)
            conn.commit()
            return inserted
        finally:
            conn.close()

    def get_manual_threshold_state(self, field, discipline):
        """Active manual value as {'value', 'effective_at'}, or None."""
        conn = self._connect()
        try:
            return self._get_manual_threshold_state(conn, field, discipline)
        finally:
            conn.close()

    def _get_manual_threshold_state(self, conn, field, discipline):
        """Read the active override within the caller's transaction."""
        event = ThresholdOverrideStore(conn).current(field, discipline)
        if event is None or event["action"] != "set":
            return None
        return {"value": float(event["value"]), "effective_at": event["effective_at"]}

    def get_manual_threshold_at(self, field, discipline, instant):
        """Manual value in force at an instant, or None when inactive."""
        conn = self._connect()
        try:
            return ThresholdOverrideStore(conn).manual_value_at(
                field, discipline, instant
            )
        finally:
            conn.close()

    def get_manual_threshold_history(self, field, discipline):
        """All journal events for a key, oldest first."""
        conn = self._connect()
        try:
            return ThresholdOverrideStore(conn).history(field, discipline)
        finally:
            conn.close()

    def get_athlete_pace_threshold_history(self, sport):
        """Return append-only pace-threshold snapshots for run or swim."""
        conn = self._connect()
        try:
            return AthleteProfileStore(conn, self.clean_value).pace_threshold_timeline(
                str(sport)
            )
        finally:
            conn.close()

    def get_athlete_ftp_history(self):
        """[(sync_date, ftp), ...] по возрастанию из append-only снэпшотов (#451)."""
        conn = self._connect()
        try:
            return AthleteProfileStore(conn, self.clean_value).ftp_history()
        finally:
            conn.close()

    def get_athlete_ftp_timeline(self):
        """Return UTC-aware FTP profile snapshot instants."""
        conn = self._connect()
        try:
            return AthleteProfileStore(conn, self.clean_value).ftp_timeline()
        finally:
            conn.close()

    def get_rhr_near(self, activity_date: str, window_days: int = 7):
        """Ближайший resting_hr из daily_health в пределах window_days дней НАЗАД
        от activity_date ("YYYY-MM-DD"), либо None (#444 S1)."""
        try:
            day = datetime.strptime(str(activity_date)[:10], "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return None
        start = (day - timedelta(days=window_days)).isoformat()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT resting_hr FROM daily_health "
                "WHERE resting_hr IS NOT NULL AND date >= ? AND date <= ? "
                "ORDER BY date DESC LIMIT 1",
                (start, day.isoformat()),
            ).fetchone()
        finally:
            conn.close()
        return row[0] if row else None

    def upsert_bike_hr_pair(self, pair: dict) -> None:
        """INSERT OR REPLACE теневой вело-пары power+HR (#444 S1)."""
        columns = [
            "activity_id", "date", "sport", "moving_minutes", "avg_hr",
            "normalized_power", "avg_power",
            "hr_zone_minutes_z1", "hr_zone_minutes_z2", "hr_zone_minutes_z3",
            "hr_zone_minutes_z4", "hr_zone_minutes_z5",
            "ftp_on_date", "ftp_verified", "rhr", "lthr", "zone_coverage_pct",
        ]
        conn = self._connect()
        try:
            conn.execute(
                f"INSERT OR REPLACE INTO bike_hr_quality_pairs ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                tuple(self.clean_value(pair.get(column)) for column in columns),
            )
            conn.commit()
        finally:
            conn.close()

    def get_bike_hr_pairs(self) -> list[dict]:
        """Все теневые вело-пары power+HR, по дате (#444 S1/S2)."""
        conn = self._connect()
        try:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM bike_hr_quality_pairs ORDER BY date, activity_id"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_database_stats(self):
        """Получение статистики по базе данных"""
        conn = self._connect()
        cursor = conn.cursor()
        
        # Подсчитываем записи в каждой таблице
        cursor.execute('SELECT COUNT(*) FROM activities')
        activities_count = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM hrv_data')
        hrv_count = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM user_settings')
        settings_count = cursor.fetchone()[0]
        
        # Новые таблицы
        try:
            cursor.execute('SELECT COUNT(*) FROM sleep_data')
            sleep_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            sleep_count = 0
            
        try:
            cursor.execute('SELECT COUNT(*) FROM daily_health')
            health_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            health_count = 0
            
        try:
            cursor.execute('SELECT COUNT(*) FROM training_status')
            training_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            training_count = 0

        try:
            cursor.execute('SELECT COUNT(*) FROM coach_decisions')
            coach_decisions_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            coach_decisions_count = 0

        try:
            cursor.execute('SELECT COUNT(*) FROM coach_proposals')
            coach_proposals_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            coach_proposals_count = 0

        try:
            cursor.execute('SELECT COUNT(*) FROM coach_constraints')
            coach_constraints_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            coach_constraints_count = 0

        try:
            cursor.execute('SELECT COUNT(*) FROM recovery_decisions')
            recovery_decisions_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            recovery_decisions_count = 0

        try:
            cursor.execute('SELECT COUNT(*) FROM session_quality_predictions')
            session_quality_predictions_count = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            session_quality_predictions_count = 0

        journal_counts = {}
        for table in (
            'session_feedback',
            'athlete_feedback_facts',
            'session_feedback_prompt_events',
            'session_quality_evaluations',
            'readiness_snapshots',
            'recovery_episodes',
        ):
            try:
                cursor.execute(f'SELECT COUNT(*) FROM {table}')
                journal_counts[table] = cursor.fetchone()[0]
            except sqlite3.OperationalError:
                journal_counts[table] = 0
        
        conn.close()
        
        return {
            'activities': activities_count,
            'hrv_data': hrv_count,
            'user_settings': settings_count,
            'sleep_data': sleep_count,
            'daily_health': health_count,
            'training_status': training_count,
            'coach_decisions': coach_decisions_count,
            'coach_proposals': coach_proposals_count,
            'coach_constraints': coach_constraints_count,
            'recovery_decisions': recovery_decisions_count,
            'session_quality_predictions': session_quality_predictions_count,
            **journal_counts,
        }
    
    # =================== НОВЫЕ МЕТОДЫ СИНХРОНИЗАЦИИ ФАЗА 1 ===================
    
    def sync_sleep_data(self, sleep_data):
        """Умная синхронизация данных сна без дублей"""
        if not sleep_data:
            return {'new': 0, 'updated': 0}
        
        conn = self._connect()
        cursor = conn.cursor()
        
        # Получаем существующие даты
        cursor.execute(
            'SELECT date, total_sleep_minutes, total_sleep_source, sleep_score, '
            'sleep_score_source FROM sleep_data'
        )
        existing = {
            row[0]: {
                'total_sleep_minutes': row[1],
                'total_sleep_source': row[2],
                'sleep_score': row[3],
                'sleep_score_source': row[4],
            }
            for row in cursor.fetchall()
        }
        
        new_count = 0
        updated_count = 0
        
        for date_str, data in sleep_data.items():
            clean_date = self.clean_value(date_str)
            
            total_source = self.clean_value(
                data.get('total_sleep_source') or 'legacy_unknown'
            )
            score_source = self.clean_value(
                data.get('sleep_score_source') or 'legacy_unknown'
            )
            incoming_provider = (
                total_source
                if total_source in {'garmin', 'intervals'}
                else score_source
                if score_source in {'garmin', 'intervals'}
                else 'legacy_unknown'
            )
            if clean_date in existing:
                current = existing[clean_date]
                updates = {}
                for column in (
                    'deep_sleep_minutes',
                    'light_sleep_minutes',
                    'rem_sleep_minutes',
                    'awakenings_count',
                    'bedtime',
                    'wakeup_time',
                    'sleep_efficiency',
                    'awake_sleep_minutes',
                    'sleep_efficiency_source',
                ):
                    if column in data:
                        updates[column] = self.clean_value(data.get(column))
                current_total_source = current['total_sleep_source']
                if 'total_sleep_minutes' in data and (
                    current['total_sleep_minutes'] is None
                    or current_total_source == total_source
                    or incoming_provider == Settings.PRIMARY_WELLNESS_SOURCE
                    or current_total_source not in {'garmin', 'intervals'}
                ):
                    updates['total_sleep_minutes'] = self.clean_value(
                        data.get('total_sleep_minutes')
                    )
                    updates['total_sleep_source'] = total_source
                    # Provenance follows its metric: a dateless update keeps the
                    # stored date only when the value is unchanged (issue #557).
                    write_observed, resolved = self._observation_provenance_update(
                        incoming_observed=data.get('total_sleep_observed_at'),
                        incoming_value=data.get('total_sleep_minutes'),
                        stored_value=current['total_sleep_minutes'],
                    )
                    if write_observed:
                        updates['total_sleep_observed_at'] = self.clean_value(resolved)
                current_score_source = current['sleep_score_source']
                current_score_provider = (
                    current['total_sleep_source']
                    if current['total_sleep_source'] in {'garmin', 'intervals'}
                    else current_score_source
                )
                if 'sleep_score' in data and (
                    current['sleep_score'] is None
                    or current_score_source == score_source
                    or incoming_provider == Settings.PRIMARY_WELLNESS_SOURCE
                    or current_score_provider not in {'garmin', 'intervals'}
                ):
                    updates['sleep_score'] = self.clean_value(data.get('sleep_score'))
                    updates['sleep_score_source'] = score_source
                    write_observed, resolved = self._observation_provenance_update(
                        incoming_observed=data.get('sleep_score_observed_at'),
                        incoming_value=data.get('sleep_score'),
                        stored_value=current['sleep_score'],
                    )
                    if write_observed:
                        updates['sleep_score_observed_at'] = self.clean_value(resolved)
                if updates:
                    clause = ', '.join(f"{column}=?" for column in updates)
                    cursor.execute(
                        f'UPDATE sleep_data SET {clause} WHERE date=?',
                        [*updates.values(), clean_date],
                    )
                updated_count += 1
            else:
                # Вставляем новую запись
                cursor.execute('''
                    INSERT INTO sleep_data 
                    (date, total_sleep_minutes, deep_sleep_minutes, light_sleep_minutes,
                     rem_sleep_minutes, awakenings_count, sleep_score, bedtime, 
                     wakeup_time, sleep_efficiency, awake_sleep_minutes,
                     total_sleep_source, sleep_score_source, sleep_efficiency_source,
                     sleep_score_observed_at, total_sleep_observed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    clean_date,
                    self.clean_value(data.get('total_sleep_minutes')),
                    self.clean_value(data.get('deep_sleep_minutes')),
                    self.clean_value(data.get('light_sleep_minutes')),
                    self.clean_value(data.get('rem_sleep_minutes')),
                    self.clean_value(data.get('awakenings_count')),
                    self.clean_value(data.get('sleep_score')),
                    self.clean_value(data.get('bedtime')),
                    self.clean_value(data.get('wakeup_time')),
                    self.clean_value(data.get('sleep_efficiency')),
                    self.clean_value(data.get('awake_sleep_minutes')),
                    total_source,
                    score_source,
                    self.clean_value(data.get('sleep_efficiency_source') or 'legacy_unknown'),
                    self.clean_value(data.get('sleep_score_observed_at')),
                    self.clean_value(data.get('total_sleep_observed_at')),
                ))
                existing[clean_date] = {
                    'total_sleep_minutes': self.clean_value(
                        data.get('total_sleep_minutes')
                    ),
                    'total_sleep_source': total_source,
                    'sleep_score': self.clean_value(data.get('sleep_score')),
                    'sleep_score_source': score_source,
                }
                new_count += 1
        
        conn.commit()
        conn.close()
        
        return {
            'new': new_count,
            'updated': updated_count
        }
    
    def sync_daily_health(self, health_data):
        """Умная синхронизация ежедневных показателей здоровья"""
        if not health_data:
            return {'new': 0, 'updated': 0}
        
        conn = self._connect()
        cursor = conn.cursor()
        columns = list(self._DAILY_HEALTH_COLUMN_TYPES)
        insert_columns = ['date'] + columns
        insert_placeholders = ', '.join('?' for _ in insert_columns)
        
        # Получаем существующие даты
        cursor.execute(
            'SELECT date, resting_hr, resting_hr_source, steps, steps_source '
            'FROM daily_health'
        )
        existing = {
            row[0]: {
                'resting_hr': row[1],
                'resting_hr_source': row[2],
                'steps': row[3],
                'steps_source': row[4],
            }
            for row in cursor.fetchall()
        }
        
        new_count = 0
        updated_count = 0
        
        for date_str, data in health_data.items():
            clean_date = self.clean_value(date_str)
            prepared = dict(data)
            for metric, source_column in (
                ('resting_hr', 'resting_hr_source'),
                ('steps', 'steps_source'),
            ):
                if metric in prepared:
                    prepared[source_column] = self.clean_value(
                        prepared.get(source_column) or 'legacy_unknown'
                    )
            
            if clean_date in existing:
                # Обновляем только переданные поля: отсутствующий ключ означает
                # «нет данных за этот проход» и не должен затирать сохранённое значение NULL-ом
                present_columns = [
                    column for column in columns if column in prepared
                ]
                current = existing[clean_date]
                for metric, source_column in (
                    ('resting_hr', 'resting_hr_source'),
                    ('steps', 'steps_source'),
                ):
                    provenance_column = self._HEALTH_PROVENANCE_COLUMNS.get(metric)

                    def _drop_provenance():
                        if provenance_column and provenance_column in present_columns:
                            present_columns.remove(provenance_column)

                    if metric not in present_columns:
                        if source_column in present_columns:
                            present_columns.remove(source_column)
                        _drop_provenance()
                        continue
                    incoming_source = prepared[source_column]
                    if not (
                        current[metric] is None
                        or current[source_column] == incoming_source
                        or incoming_source == Settings.PRIMARY_WELLNESS_SOURCE
                        or current[source_column] not in {'garmin', 'intervals'}
                    ):
                        present_columns.remove(metric)
                        if source_column in present_columns:
                            present_columns.remove(source_column)
                        _drop_provenance()
                    elif provenance_column:
                        # Provenance следует за значением: неизменное значение
                        # сохраняет дату, изменённое без даты её очищает.
                        write_observed, resolved = self._observation_provenance_update(
                            incoming_observed=prepared.get(provenance_column),
                            incoming_value=prepared.get(metric),
                            stored_value=current.get(metric),
                        )
                        if write_observed:
                            prepared[provenance_column] = self.clean_value(resolved)
                            if provenance_column not in present_columns:
                                present_columns.append(provenance_column)
                        else:
                            _drop_provenance()
                if not present_columns:
                    continue
                update_clause = ', '.join(f"{column}=?" for column in present_columns)
                column_values = [
                    self.clean_value(prepared.get(column))
                    for column in present_columns
                ]
                cursor.execute(
                    f'UPDATE daily_health SET {update_clause} WHERE date=?',
                    (*column_values, clean_date),
                )
                updated_count += 1
            else:
                # Вставляем новую запись
                prepared.setdefault('resting_hr_source', 'legacy_unknown')
                prepared.setdefault('steps_source', 'legacy_unknown')
                column_values = [
                    self.clean_value(prepared.get(column)) for column in columns
                ]
                cursor.execute(
                    f"INSERT INTO daily_health ({', '.join(insert_columns)}) VALUES ({insert_placeholders})",
                    [clean_date] + column_values,
                )
                existing[clean_date] = {
                    'resting_hr': self.clean_value(prepared.get('resting_hr')),
                    'resting_hr_source': self.clean_value(
                        prepared.get('resting_hr_source')
                    ),
                    'steps': self.clean_value(prepared.get('steps')),
                    'steps_source': self.clean_value(
                        prepared.get('steps_source')
                    ),
                }
                new_count += 1
        
        conn.commit()
        conn.close()
        
        return {
            'new': new_count,
            'updated': updated_count
        }
    
    def sync_training_status(self, status_data):
        """Синхронизация статуса тренированности"""
        if not status_data:
            return {'new': 0, 'updated': 0}
        
        conn = self._connect()
        cursor = conn.cursor()
        
        # Получаем существующие даты и известную provenance
        cursor.execute(
            'SELECT date, training_readiness_observed_at, training_readiness '
            'FROM training_status'
        )
        existing_rows = cursor.fetchall()
        existing_dates = {row[0] for row in existing_rows}
        existing_observed = {row[0]: row[1] for row in existing_rows}
        existing_readiness = {row[0]: row[2] for row in existing_rows}
        observed_index = self._TRAINING_STATUS_COLUMN_ORDER.index(
            'training_readiness_observed_at'
        )
        readiness_index = self._TRAINING_STATUS_COLUMN_ORDER.index(
            'training_readiness'
        )
        
        new_count = 0
        updated_count = 0
        stale_readiness_rejected = 0
        
        for date_str, data in status_data.items():
            clean_date = self.clean_value(date_str)
            column_values = [self.clean_value(data.get(column)) for column in self._TRAINING_STATUS_COLUMN_ORDER]
            # Provenance следует за значением: дата сохраняется только при
            # неизменном значении, изменённое без даты её очищает (issue #557).
            write_observed, resolved = self._observation_provenance_update(
                incoming_observed=data.get('training_readiness_observed_at'),
                incoming_value=data.get('training_readiness'),
                stored_value=existing_readiness.get(clean_date),
            )
            column_values[observed_index] = (
                self.clean_value(resolved)
                if write_observed
                else existing_observed.get(clean_date)
            )
            # Строка принадлежит дню синка, метрика — своему наблюдению: датированная
            # более старая запись не откатывает подтверждённое измерение (issue #565).
            # Отклонение фиксируется по факту записи (ниже), поэтому счётчик не может
            # разойтись с решением CASE и отдельный разбор дат в Python не нужен.
            incoming_observed = self.clean_value(data.get('training_readiness_observed_at'))
            insert_columns = ['date'] + self._TRAINING_STATUS_COLUMN_ORDER
            insert_placeholders = ', '.join('?' for _ in insert_columns)
            
            if clean_date in existing_dates:
                assignments = []
                parameters = []
                for index, column in enumerate(self._TRAINING_STATUS_COLUMN_ORDER):
                    if column in self._READINESS_GUARDED_COLUMNS:
                        # A missing readiness score means this sync did not
                        # observe a new measurement. Preserve both the last
                        # value and its provenance (including a valid zero).
                        if data.get('training_readiness') is None:
                            assignments.append(f"{column}={column}")
                            continue
                        # CASE сравнивает дату измерения *текущей* строки с входящей,
                        # поэтому более старая запись не перезаписывает более новую
                        # даже при конкурентном писателе (окна TOCTOU нет).
                        assignments.append(
                            f"{column}=CASE WHEN date(?) IS NOT NULL "
                            f"AND date(training_readiness_observed_at) IS NOT NULL "
                            f"AND date(training_readiness_observed_at) > date(?) "
                            f"THEN {column} ELSE ? END"
                        )
                        parameters.extend(
                            [incoming_observed, incoming_observed, column_values[index]]
                        )
                    else:
                        assignments.append(f"{column}=?")
                        parameters.append(column_values[index])
                cursor.execute(
                    f"UPDATE training_status SET {', '.join(assignments)} WHERE date=?",
                    (*parameters, clean_date)
                )
                # Отклонение определяем по факту: если датированная входящая дата не
                # оказалась в строке, значит победила сохранённая (более новая) — это
                # и есть откат, о котором должен узнать синк-слой.
                if incoming_observed:
                    written = cursor.execute(
                        'SELECT training_readiness_observed_at FROM training_status WHERE date=?',
                        (clean_date,)
                    ).fetchone()
                    if written is not None and written[0] != column_values[observed_index]:
                        stale_readiness_rejected += 1
                updated_count += 1
            else:
                cursor.execute(
                    f"INSERT INTO training_status ({', '.join(insert_columns)}) VALUES ({insert_placeholders})",
                    [clean_date] + column_values
                )
                existing_dates.add(clean_date)
                existing_observed[clean_date] = column_values[observed_index]
                existing_readiness[clean_date] = column_values[readiness_index]
                new_count += 1
        
        conn.commit()
        conn.close()
        
        return {
            'new': new_count,
            'updated': updated_count,
            'stale_readiness_rejected': stale_readiness_rejected
        }
    
    # =================== МЕТОДЫ ПОЛУЧЕНИЯ НОВЫХ ДАННЫХ ===================
    
    def get_sleep_data(self, days=30):
        """Получение данных сна за последние N дней"""
        conn = self._connect()
        
        cutoff_date = self._cutoff_date(days)
        
        query = '''
            SELECT * FROM sleep_data 
            WHERE date >= ?
            ORDER BY date DESC
        '''
        
        try:
            df = pd.read_sql_query(query, conn, params=(cutoff_date,))
        except pd.io.sql.DatabaseError:
            # Таблица не существует
            df = pd.DataFrame()
        
        conn.close()
        
        # Преобразование даты в datetime если она есть  
        if not df.empty and 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce')
        
        return df
    
    def get_daily_health(self, days=30):
        """Получение ежедневных показателей здоровья за последние N дней"""
        conn = self._connect()
        
        cutoff_date = self._cutoff_date(days)
        
        query = '''
            SELECT * FROM daily_health 
            WHERE date >= ?
            ORDER BY date DESC
        '''
        
        try:
            df = pd.read_sql_query(query, conn, params=(cutoff_date,))
        except pd.io.sql.DatabaseError:
            # Таблица не существует
            df = pd.DataFrame()
        
        conn.close()
        
        # Преобразование даты в datetime если она есть  
        if not df.empty and 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce')
        
        return df
    
    def get_training_status_history(self, days=90):
        """Получение истории статуса тренированности за последние N дней"""
        conn = self._connect()
        
        cutoff_date = self._cutoff_date(days)
        
        query = '''
            SELECT * FROM training_status 
            WHERE date >= ?
            ORDER BY date DESC
        '''
        
        try:
            df = pd.read_sql_query(query, conn, params=(cutoff_date,))
        except pd.io.sql.DatabaseError:
            # Таблица не существует
            df = pd.DataFrame()
        
        conn.close()
        
        # Преобразование даты в datetime если она есть  
        if not df.empty and 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce')
        
        return df
