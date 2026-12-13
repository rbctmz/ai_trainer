import os
import sys
from dataclasses import replace
from pathlib import Path

from config.database_paths import (
    DatabasePathError, DatabasePaths, prepare_private_database_path,
    resolve_database_paths, runtime_database_path,
)
from dotenv import load_dotenv
from config.cloud_backup import cloud_config_path

# Загрузка переменных окружения
load_dotenv()


def _env_flag(name: str, default: str = "0") -> bool:
    raw_value = os.getenv(name, default)
    return str(raw_value or "").strip().lower() in {"1", "true", "yes", "on"}


def _positive_int_env(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _primary_activity_source() -> str:
    """ADR-0008: which provider is authoritative for canonical fields and the
    legacy `source_tss` projection. Default 'garmin' (backward compatibility);
    the Intervals quickstart sets PRIMARY_ACTIVITY_SOURCE=intervals. An unknown
    value is a configuration error → fail-fast (never silently guess)."""
    value = (os.getenv("PRIMARY_ACTIVITY_SOURCE", "garmin") or "garmin").strip().lower()
    if value not in {"garmin", "intervals"}:
        raise ValueError(
            "PRIMARY_ACTIVITY_SOURCE must be 'garmin' or 'intervals', "
            f"got {value!r}"
        )
    return value


def _primary_wellness_source() -> str:
    """Provider whose overlapping recovery metrics win deterministically.

    By default wellness follows the canonical activity source so the Intervals
    quickstart needs only one switch.  A dedicated variable remains available
    for mixed-provider installations.
    """
    default = os.getenv("PRIMARY_ACTIVITY_SOURCE", "garmin") or "garmin"
    value = (os.getenv("PRIMARY_WELLNESS_SOURCE", default) or default).strip().lower()
    if value not in {"garmin", "intervals"}:
        raise ValueError(
            "PRIMARY_WELLNESS_SOURCE must be 'garmin' or 'intervals', "
            f"got {value!r}"
        )
    return value


def _database_paths() -> DatabasePaths:
    try:
        home = str(Path.home())
    except RuntimeError:
        home = None
    return resolve_database_paths(os.environ, platform=sys.platform, home=home, cwd=str(Path.cwd()))


def _backup_directory() -> str:
    if "BACKUP_DIR" in os.environ:
        return os.environ["BACKUP_DIR"]
    platform_env = {key: os.environ[key] for key in ("LOCALAPPDATA", "XDG_DATA_HOME") if key in os.environ}
    default = resolve_database_paths(platform_env, platform=sys.platform, home=str(Path.home()), cwd=str(Path.cwd()))
    return str(Path(default.real).parent / "backups")


class Settings:
    """Настройки приложения"""

    PLANNING_BUILD_PREVIEW_TTL_SECONDS = _positive_int_env("PLANNING_BUILD_PREVIEW_TTL_SECONDS", 1800)
    PLANNING_BUILD_PREVIEW_RETENTION_DAYS = _positive_int_env("PLANNING_BUILD_PREVIEW_RETENTION_DAYS", 7)
    
    # AI Провайдеры
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-3.5-turbo")
    
    ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
    ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-3-haiku-20240307")

    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
    # Live model name for DeepSeek V4.1 Flash. The retired names
    # (deepseek-v4-flash, deepseek-v4-flash-vision-exp, deepseek-chat,
    # deepseek-reasoner) are still accepted and routed to this model.
    DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
    DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    
    GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
    GOOGLE_MODEL = os.getenv("GOOGLE_MODEL", "gemini-2.5-flash")
    
    OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:4b")

    # Maximum assistant output size for AI-generated answers. The previous
    # hardcoded 1000-token cap was too low for coach responses with tool-backed
    # context and caused mid-sentence truncation.
    AI_RESPONSE_MAX_TOKENS = int(os.getenv("AI_RESPONSE_MAX_TOKENS", 1800))

    # Swim Coach parse turns carry a whole program as tool arguments, which
    # easily exceeds the global answer budget above and used to truncate
    # mid-JSON (issue #890). This swim-scoped ceiling only raises the limit
    # for swim-import turns; the global cap is unchanged for every other call.
    SWIM_COACH_RESPONSE_MAX_TOKENS = int(os.getenv("SWIM_COACH_RESPONSE_MAX_TOKENS", 4096))

    # Sampling temperature for native function-calling (tool) requests.
    # Tool selection and JSON arguments must be deterministic, so this defaults
    # to 0.0 while free-text responses keep the higher sampling temperature
    # (see DeepSeek native-tools spike, issue #440).
    AI_TOOLS_TEMPERATURE = float(os.getenv("AI_TOOLS_TEMPERATURE", "0.0"))

    # DeepSeek V4.1 Flash runs with thinking enabled by default (effort=high) and
    # bills the hidden reasoning from the same output budget as the visible
    # answer. With AI_RESPONSE_MAX_TOKENS=1800 that emptied athlete-facing
    # answers (issue #558), and thinking mode ignores `temperature`, which is how
    # #440 gets deterministic tool selection. Coach calls therefore disable
    # thinking unless this is switched on explicitly.
    AI_DEEPSEEK_THINKING = _env_flag("AI_DEEPSEEK_THINKING", "0")
    
    # Провайдер по умолчанию
    DEFAULT_AI_PROVIDER = os.getenv("DEFAULT_AI_PROVIDER", "openai")
    
    # Garmin Connect
    GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
    GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
    GARMIN_SWIM_MCP_SCRIPT = os.getenv("GARMIN_SWIM_MCP_SCRIPT", "")

    # Intervals.icu (опционально) — персональный API key для sync planned workouts
    INTERVALS_ICU_API_KEY = os.getenv("INTERVALS_ICU_API_KEY")
    INTERVALS_ICU_ATHLETE_ID = os.getenv("INTERVALS_ICU_ATHLETE_ID", "0")
    INTERVALS_ICU_BASE_URL = os.getenv("INTERVALS_ICU_BASE_URL", "https://intervals.icu")

    # Первичный источник активностей (ADR-0008): чей provider-link определяет
    # канонические поля и legacy-проекцию source_tss при двух источниках. Дефолт
    # 'garmin' (обратная совместимость); Intervals quickstart задаёт 'intervals';
    # неизвестное значение → fail-fast.
    PRIMARY_ACTIVITY_SOURCE = _primary_activity_source()
    PRIMARY_WELLNESS_SOURCE = _primary_wellness_source()

    # База данных
    AUTO_BACKUP_ENABLED = _env_flag("AUTO_BACKUP_ENABLED", "0")
    BACKUP_DIR = _backup_directory()
    CLOUD_BACKUP_CONFIG = cloud_config_path()

    _DATABASE_PATHS = _database_paths()
    DATABASE_PATH = _DATABASE_PATHS.real
    DEMO_DATABASE_PATH = _DATABASE_PATHS.demo

    @classmethod
    def runtime_database_path(cls, *, prepare: bool = False) -> str:
        """Проверить выбранный default до открытия; explicit путь сохраняется."""
        selection = cls._DATABASE_PATHS
        if cls.DATABASE_PATH != selection.real:
            # In-process explicit injection (tests/admin callers) is intentional.
            if not str(cls.DATABASE_PATH or "").strip():
                raise DatabasePathError("database_path_invalid: empty DATABASE_PATH")
            selection = replace(selection, real=str(cls.DATABASE_PATH), origin="injected")
        path = runtime_database_path(selection)
        if prepare and selection.origin == "platform":
            prepare_private_database_path(path)
        return path

    CHATS_DIR = os.getenv("CHATS_DIR", "chats")
    # Canonical IANA timezone for prospective scientific cutoffs.  Recovery
    # evidence fails closed if this value is invalid.
    ATHLETE_TIMEZONE = os.getenv("ATHLETE_TIMEZONE", "Europe/Moscow")

    # Disable live side effects during isolated API verification.
    ACCEPTANCE_MODE = _env_flag("ACCEPTANCE_MODE", "0")

    # Пороги пользователя
    USER_FTP = int(os.getenv("USER_FTP", 250))
    USER_LTHR = int(os.getenv("USER_LTHR", 170))
    USER_MAX_HR = int(os.getenv("USER_MAX_HR", 185))
    # #887: явность env влияет на маркировку источника в резолвере порогов —
    # встроенный дефолт не должен выдаваться за заданное атлетом значение.
    USER_FTP_EXPLICIT = "USER_FTP" in os.environ
    USER_LTHR_EXPLICIT = "USER_LTHR" in os.environ
    
    # Параметры модели Банистера по умолчанию
    BANISTER_K1 = 1.0
    BANISTER_K2 = 2.0
    BANISTER_TAU1 = 42.0
    BANISTER_TAU2 = 7.0
    
    # Окна для расчёта CTL/ATL
    CTL_WINDOW = 42  # дней
    ATL_WINDOW = 7   # дней
    
    # HRV пороги
    HRV_DFA_AEROBIC_THRESHOLD = 0.75
    HRV_DFA_ANAEROBIC_THRESHOLD = 0.5

    # Garmin FIT SDK (опционально) — путь к FitCSVTool.jar для сборки .fit из CSV
    FIT_SDK_JAR = os.getenv("FIT_SDK_JAR", "")
